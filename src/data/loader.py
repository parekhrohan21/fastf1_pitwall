"""
Multi-source Formula 1 data ingestion, caching, and analytical computation layer.

Architecture & Guardrails:
  1. Zero-Auth 4-Tier Pipeline (ADR-031):
     - Tier 1: Local pre-cached FastF1 `.ff1pkl` sessions (`./cache` and legacy
       read-only `./src/data/cache` fallback).
     - Tier 2: Free OpenF1 API (`api.openf1.org/v1`) for 2023–present laps, stints,
       pit stops, 6-channel car telemetry, 3D GPS track coordinates, weather, and
       race control messages.
     - Tier 3: Free MultiViewer Circuit API (`api.multiviewer.app`) for corner apex
       geometry and track rotation.
     - Tier 4: Free Jolpica-F1 API (`api.jolpi.ca/ergast/f1`) for 2018–present
       schedules, standings, grids, and race classifications (plus optional F1TV
       LiveTiming sign-in when `F1_USERNAME` / `F1_PASSWORD` are configured).
  2. Anti-Bot TLS Impersonation: Patches FastF1 / requests transport via `curl_cffi`
     (`chrome124`) to avoid CloudFront / Cloudflare HTTP 403 blocks on cloud hosts.
  3. Streamlit Caching Rules (#203 / ADR-035):
     - Unhashable session objects use `@st.cache_resource(max_entries=8)`.
     - Analytical builders use `@st.cache_data` keyed on `sess_k: str` and plain
       `pd.DataFrame(session.laps)` copies (stripping FastF1 `Laps` subclasses so
       Streamlit's hasher never fails).
     - Per-lap ~3,000-row telemetry subclasses are memoised in `st.session_state`
       via `get_telemetry_cached()`.
"""

import os
import re
import io
import json
import time
import glob
import shutil
import hashlib
import streamlit as st
import fastf1
import pandas as pd
import numpy as np
import urllib3
import logging
import threading
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit, urlencode, quote
from curl_cffi import requests as curl_requests
from src.data import replay
from src.ui.styles import TEAM_COLOURS, COMPOUND_COLOURS, TRACK_STATUS_MAP

# ── FastF1 & Free API disk caches ────────────────────────────────────────────
# CHANGE (#203): Unify CACHE_DIR with ./cache (matching README, AGENT.md, and
# Dockerfile's -v "$PWD/cache:/app/cache"), with FASTF1_CACHE_DIR env override.
# Keep src/data/cache (LEGACY_CACHE_DIR) as a read-only fallback so existing
# local caches continue to hit without re-downloading.
ROOT_CACHE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "cache"))
LEGACY_CACHE_DIR = os.path.join(os.path.dirname(__file__), "cache")
CACHE_DIR = os.path.abspath(os.environ.get("FASTF1_CACHE_DIR") or ROOT_CACHE_DIR)
FREE_API_CACHE_DIR = os.path.join(CACHE_DIR, "free_api_cache")
LEGACY_FREE_API_CACHE_DIR = os.path.join(LEGACY_CACHE_DIR, "free_api_cache")
os.makedirs(CACHE_DIR, exist_ok=True)
os.makedirs(FREE_API_CACHE_DIR, exist_ok=True)
fastf1.Cache.enable_cache(CACHE_DIR)
_TELEMETRY_LOCK = threading.Lock()

# ── Optional F1 account sign-in (only used when credentials are provided) ────
# Since October 2026 livetiming.formula1.com returns HTTP 401 unless an F1TV
# subscription token is passed. To keep Pit Wall 100% free with NO sign-in
# required, load_session() automatically uses:
#   1. Local pre-cached FastF1 sessions (./cache and ./src/data/cache)
#   2. OpenF1 API (https://api.openf1.org/v1) — free, no-auth telemetry, laps,
#      stints, pit stops, weather, race control, car_data, location & results
#   3. MultiViewer API (https://api.multiviewer.app/api/v1/circuits) — free,
#      no-auth circuit layout & corner apex geometry
#   4. Jolpica-F1 API (https://api.jolpi.ca/ergast/f1) — free, no-auth schedules,
#      historical results, standings, lap times & pit stops (1950–present)
# Optional F1_USERNAME / F1_PASSWORD credentials remain supported as an optional
# pass-through for users who also wish to query livetiming.formula1.com directly.
# Settings FastF1 reads from environment variables: account e-mail, password,
# and which sign-in method to use.
_F1_CRED_KEYS = ("F1_USERNAME", "F1_PASSWORD", "FASTF1_AUTH_METHOD")


def _bridge_f1_secrets():
    """Copy F1 credentials from Streamlit secrets into os.environ.

    FastF1 only looks at environment variables, while Streamlit Cloud users
    store credentials in st.secrets (.streamlit/secrets.toml). A value already
    set in the environment wins and is never overwritten.
    """
    for key in _F1_CRED_KEYS:
        if os.environ.get(key):
            continue  # environment variable already set: keep it
        try:
            val = st.secrets.get(key)
        except Exception:
            return  # no secrets.toml at all: nothing to bridge
        if val:
            os.environ[key] = str(val)


# Run once at import so credentials are in place before any session loads.
_bridge_f1_secrets()


def f1_credentials_configured() -> bool:
    """True if optional F1 account credentials are set in env or st.secrets."""
    return bool(os.environ.get("F1_USERNAME") and os.environ.get("F1_PASSWORD"))


def f1_sign_in_error():
    """Optional F1 account sign-in check.

    Returns None when no F1 credentials are configured because Pit Wall uses
    free, no-sign-in APIs (OpenF1, Jolpica-F1, MultiViewer) and local cache by
    default. Only attempts token sign-in when F1_USERNAME and F1_PASSWORD are
    explicitly set.
    """
    if not f1_credentials_configured():
        return None  # default path: free APIs, no sign-in needed
    try:
        # Signs in (or reuses a stored, still-valid token) so that later
        # livetiming.formula1.com requests carry an Authorization header.
        from fastf1.internals.f1account import get_token
        get_token()
    except Exception:
        # Never block session loading if optional F1 account sign-in fails;
        # the free no-sign-in API pipeline will handle loading.
        return None
    return None



# ── Cloudflare / CloudFront bypass via curl_cffi ─────────────────────────────
_PATCH_STATUS = {
    "imported": False,
    "import_err": None,
    "patched": False,
    "request_errs": [],
    "last_data_source": "Not loaded yet",
}


def test_curl_cffi_request():
    """Diagnostic: test connectivity to free no-sign-in F1 APIs and F1 livetiming."""
    lines = []
    try:
        import requests as _req
        for label, url in [
            ("OpenF1 (Free Telemetry API)", "https://api.openf1.org/v1/sessions?year=2024"),
            ("Jolpica-F1 (Free Ergast API)", "https://api.jolpi.ca/ergast/f1/2024.json"),
            ("MultiViewer (Free Circuit API)", "https://api.multiviewer.app/api/v1/circuits/63/2024"),
            ("F1 LiveTiming Static", "https://livetiming.formula1.com/static/StreamingStatus.json"),
        ]:
            try:
                r = _req.get(url, timeout=8, headers={"User-Agent": "FastF1-PitWall/1.0"})
                lines.append(f"{label}: HTTP {r.status_code} ({len(r.content):,} bytes)")
            except Exception as exc:
                lines.append(f"{label}: Error ({exc})")
        return "\n".join(lines)
    except Exception as exc:
        import traceback
        return f"Error: {exc}\n{traceback.format_exc()}"


try:
    import requests
    import requests.adapters
    from curl_cffi import requests as curl_requests
    from requests.structures import CaseInsensitiveDict

    _PATCH_STATUS["imported"] = True
    # Hosts whose requests are re-sent through curl_cffi with a Chrome TLS
    # fingerprint, because CloudFront / Cloudflare block the default Python
    # TLS handshake on cloud servers. Matched as substrings of the URL.
    _F1_DOMAINS = (
        "formula1.com",
        "fastf1.dev",
        "ergast.com",
        "jolpica.net",
        "jolpi.ca",
        "openf1.org",
        "multiviewer.app",
    )
    # F1 account sign-in hosts are left to plain `requests`: the sign-in flow
    # depends on requests' own cookie and redirect handling, and these hosts do
    # not need the browser fingerprint. Matched against the exact hostname.
    _F1_AUTH_HOSTS = (
        "id.formula1.com",
        "account.formula1.com",
        "api.formula1.com",
        "f1login.fastf1.dev",
    )
    # keep the original so non-F1 traffic (and auth hosts) use it unchanged
    _original_adapter_send = requests.adapters.HTTPAdapter.send

    def _patched_adapter_send(
        self, request, stream=False, timeout=None,
        verify=True, cert=None, proxies=None,
    ):
        """Replacement for ``HTTPAdapter.send`` that fetches F1 data hosts through curl_cffi.

        Requests to the hosts in ``_F1_DOMAINS`` (except the sign-in hosts in
        ``_F1_AUTH_HOSTS``) are re-sent with a Chrome TLS fingerprint, first through
        ``F1_PROXY`` when one is set and then directly, so CloudFront / Cloudflare
        bot checks on cloud hosting do not block them. The curl_cffi response is
        wrapped in a ``requests.Response`` so FastF1 and requests_cache see the type
        they expect. If every attempt fails, the errors are logged to
        ``_PATCH_STATUS["request_errs"]`` (shown in the sidebar diagnostics) and the
        request falls through to the original adapter.
        """
        url = getattr(request, "url", "") or ""
        host = urlsplit(url).hostname or ""
        # Only F1 data hosts are rerouted; everything else falls through to the
        # original requests adapter at the end of this function.
        if (any(domain in url for domain in _F1_DOMAINS)
                and host not in _F1_AUTH_HOSTS):
            # Drop hop-by-hop headers curl manages itself, and the Python
            # User-Agent, which would undo the Chrome impersonation.
            hdrs = {k: v for k, v in request.headers.items()
                    if k not in ("TE", "Connection", "Transfer-Encoding",
                                 "Keep-Alive", "Proxy-Authorization", "Upgrade",
                                 "User-Agent")}

            # Minimal stand-in for urllib3's raw response, so curl_cffi's reply
            # can be wrapped in a normal requests.Response that FastF1 accepts.
            class MockRaw:
                """Stand-in for urllib3's raw response: requests_cache reads these attributes when it stores a response."""
                def __init__(self, url, headers=None, reason=None, status=None):
                    self._request_url = url
                    self.decode_content = True
                    self.headers = headers
                    self.reason = reason
                    self.status = status
                    self.version = 11
                    self.closed = True

            # Optional proxy (env var or Streamlit secret) for networks where
            # F1 hosts are blocked even with impersonation.
            proxy_url = os.environ.get("F1_PROXY")
            if not proxy_url and hasattr(st, "secrets"):
                try:
                    proxy_url = st.secrets.get("F1_PROXY")
                except Exception:
                    pass

            def do_curl_request(p_url):
                """Send the request with curl_cffi (optionally via proxy ``p_url``) and return it as a ``requests.Response``."""
                curl_proxies = None
                if p_url:
                    curl_proxies = {"http": p_url, "https": p_url}

                curl_resp = curl_requests.request(
                    method=request.method,
                    url=url,
                    headers=hdrs,
                    data=request.body,
                    timeout=timeout or 30,
                    impersonate="chrome124",
                    allow_redirects=True,
                    proxies=curl_proxies,
                )

                resp = requests.Response()
                resp.status_code = curl_resp.status_code
                resp.url = str(curl_resp.url)
                resp._content = curl_resp.content
                resp.encoding = curl_resp.encoding or "utf-8"
                resp.headers = CaseInsensitiveDict(dict(curl_resp.headers))
                resp.request = request
                resp.history = []
                resp.reason = "OK" if curl_resp.status_code < 400 else "Error"

                resp.raw = MockRaw(
                    url=str(curl_resp.url),
                    headers=CaseInsensitiveDict(dict(curl_resp.headers)),
                    reason=resp.reason,
                    status=curl_resp.status_code
                )
                return resp

            errors = []

            if proxy_url:
                try:
                    resp = do_curl_request(proxy_url)
                    if resp.status_code < 400:
                        return resp
                    errors.append(f"Proxy request status: {resp.status_code}")
                except Exception as e:
                    errors.append(f"Proxy request exception: {e}")

                try:
                    resp = do_curl_request(None)
                    if resp.status_code < 400:
                        return resp
                    errors.append(f"Fallback direct request status: {resp.status_code}")
                except Exception as e:
                    errors.append(f"Fallback direct request exception: {e}")
            else:
                try:
                    resp = do_curl_request(None)
                    if resp.status_code < 400:
                        return resp
                    errors.append(f"Direct request status: {resp.status_code}")
                except Exception as e:
                    errors.append(f"Direct request exception: {e}")

            import traceback
            _PATCH_STATUS["request_errs"].append({
                "url": url,
                "err": " | ".join(errors),
                "traceback": traceback.format_exc(),
            })

        return _original_adapter_send(
            self, request,
            stream=stream, timeout=timeout,
            verify=verify, cert=cert, proxies=proxies,
        )

    requests.adapters.HTTPAdapter.send = _patched_adapter_send
    _PATCH_STATUS["patched"] = True
except Exception as exc:
    import traceback
    _PATCH_STATUS["import_err"] = f"{exc}\n{traceback.format_exc()}"



def hex_to_rgb(hex_col: str) -> str:
    """Convert a `#RRGGBB` or `#RGB` hex colour string to `'R,G,B'` for CSS `rgba(...)` rules."""
    hex_col = hex_col.lstrip("#")
    # Expand 3-digit shorthand hex (e.g. 'F80' -> 'FF8800') before base-16 parsing
    if len(hex_col) == 3:
        hex_col = "".join([c*2 for c in hex_col])
    try:
        return ",".join(str(int(hex_col[i:i+2], 16)) for i in (0, 2, 4))
    except Exception:
        # Fall back to McLaren papaya orange if a malformed colour string is supplied
        return "255, 135, 0"


# Constructor name fragment -> logo name on F1's media server: (2019-2023 path, 2024+ path).
# None: the team did not race in those seasons. "racing bulls" must come before "rb".
_TEAM_LOGOS = {
    "red bull": ("red-bull-racing", "redbullracing"),
    "ferrari": ("ferrari", "ferrari"),
    "mclaren": ("mclaren", "mclaren"),
    "mercedes": ("mercedes", "mercedes"),
    "aston martin": ("aston-martin", "astonmartin"),
    "haas": ("haas-f1-team", "haas"),
    "williams": ("williams", "williams"),
    "alpine": ("alpine", "alpine"),
    "racing bulls": (None, "racingbulls"),
    "vcarb": (None, "racingbulls"),
    "rb": (None, "racingbulls"),
    "sauber": (None, "kicksauber"),
    "audi": (None, "audi"),
    "cadillac": (None, "cadillac"),
    "alfa romeo": ("alfa-romeo", None),
    "racing point": ("racing-point", None),
    "renault": ("renault", None),
    "alphatauri": ("alphatauri", None),
    "toro rosso": ("toro-rosso", None),
}


def _team_logo(team: str, year: int = 2024, dark: bool = True) -> str:
    """
    URL of a constructor's logo on F1's media server for `year`, or "" when there is none.

    F1 stopped adding logos to the old path after 2025, so 2024+ uses the path of its current
    site. From 2025 that has white and black versions, picked by `dark` (the page theme); the
    2024 logos are coloured tiles that suit both. There are no logos before 2019.
    """
    t = team.lower()
    names = next((v for k, v in _TEAM_LOGOS.items() if k in t), None)
    if names is None or year < 2019:
        return ""
    old, new = names
    if year < 2024:
        if old == "alfa-romeo" and year < 2022:
            old = "alfa-romeo-racing"
        return f"https://media.formula1.com/content/dam/fom-website/teams/{year}/{old}-logo.png" if old else ""
    if new == "racingbulls" and year == 2024:
        new = "rb"      # the team's name that season
    if not new:
        return ""
    version = "" if year == 2024 else "white" if dark else "black"
    return ("https://media.formula1.com/image/upload/c_fit,h_90,w_330/q_auto/common/f1/"
            f"{year}/{new}/{year}{new}logo{version}.webp")


def _team_colour(team: str) -> str:
    """Return the livery hex colour for `team` by substring-matching `TEAM_COLOURS` (`#FF8700` fallback)."""
    for k, v in TEAM_COLOURS.items():
        if k.lower() in team.lower():
            return v
    return "#FF8700"


# ── Free No-Sign-In Multi-Source F1 Data Engine ──────────────────────────────
# Review notes (Free No-Sign-In API Integration):
#  - Since October 2026, Formula 1's static timing server (livetiming.formula1.com)
#    returns HTTP 401 without a paid F1TV subscription token.
#  - To make Pit Wall work 100% free without any user account or sign-in:
#      1. Local pre-cached FastF1 `.ff1pkl` sessions in either `./src/data/cache`
#         or `./cache` are detected upfront (`_has_cached_fastf1_session`) and loaded
#         directly from disk without hitting `livetiming.formula1.com`.
#      2. Uncached 2023–present sessions load automatically via the free, open-source
#         OpenF1 API (`https://api.openf1.org/v1`) for laps, stints, pit stops,
#         6-channel car telemetry (`car_data`), 3D track coordinates (`location`),
#         weather, race control messages, positions, drivers, and session results,
#         paired with the free MultiViewer Circuit API (`https://api.multiviewer.app`)
#         for corner apex geometry and Jolpica-F1 (`https://api.jolpi.ca/ergast/f1`)
#         for championship & grid metadata.
#      3. Historical 2018–2022 sessions (and any fallback sessions) load via the
#         free Jolpica-F1 API (`results`, `qualifying`, `sprint`, `laps`, `pitstops`)
#         plus MultiViewer circuit geometry and a circuit-calibrated kinematic
#         telemetry model when raw 3.7 Hz sensor streams are unavailable.
#  - Rate-limiting & caching: OpenF1 enforces ~3 req/s; `_free_api_get_json` caches
#    every JSON response to disk under `FREE_API_CACHE_DIR` and paces uncached
#    requests by 0.36 s with automatic HTTP 429 exponential-backoff retry.

_OPENF1_BASE = "https://api.openf1.org/v1"
_JOLPICA_BASE = "https://api.jolpi.ca/ergast/f1"
_MULTIVIEWER_BASE = "https://api.multiviewer.app/api/v1"
_OPENF1_RATE_LOCK = threading.Lock()
_OPENF1_LAST_REQ_TS = 0.0
_OPENF1_MIN_INTERVAL_S = 0.36

_SESSION_CODE_TO_NAMES = {
    "FP1": ("Practice 1",),
    "Practice 1": ("Practice 1",),
    "FP2": ("Practice 2",),
    "Practice 2": ("Practice 2",),
    "FP3": ("Practice 3",),
    "Practice 3": ("Practice 3",),
    "Q": ("Qualifying",),
    "Qualifying": ("Qualifying",),
    "SQ": ("Sprint Qualifying", "Sprint Shootout"),
    "Sprint Qualifying": ("Sprint Qualifying", "Sprint Shootout"),
    "SS": ("Sprint Shootout", "Sprint Qualifying"),
    "Sprint Shootout": ("Sprint Shootout", "Sprint Qualifying"),
    "S": ("Sprint",),
    "Sprint": ("Sprint",),
    "R": ("Race",),
    "Race": ("Race",),
}

_SESSION_CODE_TO_CANONICAL = {
    "FP1": "Practice 1",
    "Practice 1": "Practice 1",
    "FP2": "Practice 2",
    "Practice 2": "Practice 2",
    "FP3": "Practice 3",
    "Practice 3": "Practice 3",
    "Q": "Qualifying",
    "Qualifying": "Qualifying",
    "SQ": "Sprint Qualifying",
    "Sprint Qualifying": "Sprint Qualifying",
    "SS": "Sprint Shootout",
    "Sprint Shootout": "Sprint Shootout",
    "S": "Sprint",
    "Sprint": "Sprint",
    "R": "Race",
    "Race": "Race",
}


def _free_api_get_json(url: str, timeout: int = 15, use_cache: bool = True, retries: int = 4):
    """Fetch JSON from a free F1 API (OpenF1, Jolpica, MultiViewer) with disk cache and 429 retry."""
    global _OPENF1_LAST_REQ_TS
    cache_key = hashlib.sha256(url.encode("utf-8")).hexdigest()
    cache_path = os.path.join(FREE_API_CACHE_DIR, f"{cache_key}.json")
    legacy_cache_path = os.path.join(LEGACY_FREE_API_CACHE_DIR, f"{cache_key}.json")

    if use_cache:
        for candidate in (cache_path, legacy_cache_path):
            if os.path.exists(candidate):
                try:
                    with open(candidate, "r", encoding="utf-8") as f:
                        return json.load(f)
                except Exception:
                    pass

    is_openf1 = "openf1.org" in url
    last_err = None

    for attempt in range(retries):
        if is_openf1:
            with _OPENF1_RATE_LOCK:
                now = time.monotonic()
                wait_s = _OPENF1_MIN_INTERVAL_S - (now - _OPENF1_LAST_REQ_TS)
                if wait_s > 0:
                    time.sleep(wait_s)
                _OPENF1_LAST_REQ_TS = time.monotonic()

        try:
            import requests as _req
            resp = _req.get(
                url,
                headers={"User-Agent": "FastF1-PitWall/1.0", "Accept": "application/json"},
                timeout=timeout,
            )
            if resp.status_code == 200:
                data = resp.json()
                if use_cache and data is not None:
                    try:
                        with open(cache_path, "w", encoding="utf-8") as f:
                            json.dump(data, f)
                    except Exception:
                        pass
                return data
            if resp.status_code == 404:
                return None
            if resp.status_code in (429, 500, 502, 503, 504):
                time.sleep(1.0 * (attempt + 1))
                continue
            return None
        except Exception as exc:
            last_err = exc
            time.sleep(0.6 * (attempt + 1))

    if last_err:
        logging.debug(f"Free API GET failed for {url}: {last_err}")
    return None


class FreeF1Telemetry(pd.DataFrame):
    """FastF1-compatible Telemetry DataFrame supporting .add_distance()."""

    @property
    def _constructor(self):
        return FreeF1Telemetry

    def add_distance(self):
        """Integrate Speed (km/h) over Time to populate Distance (m) and RelativeDistance."""
        if self.empty:
            if "Distance" not in self.columns:
                self["Distance"] = pd.Series(dtype=float)
            if "RelativeDistance" not in self.columns:
                self["RelativeDistance"] = pd.Series(dtype=float)
            return self

        if "Distance" not in self.columns or self["Distance"].isna().all():
            if "Time" in self.columns and "Speed" in self.columns:
                t_sec = (
                    self["Time"].dt.total_seconds()
                    if pd.api.types.is_timedelta64_dtype(self["Time"])
                    else pd.to_numeric(self["Time"], errors="coerce")
                )
                dt = t_sec.diff().fillna(0.0).clip(lower=0.0, upper=5.0)
                spd_mps = pd.to_numeric(self["Speed"], errors="coerce").fillna(0.0) / 3.6
                dist = (spd_mps * dt).cumsum()
                self["Distance"] = dist.astype(float)
            else:
                self["Distance"] = np.linspace(0.0, 5000.0, len(self))

        max_d = float(self["Distance"].max()) if not self["Distance"].empty else 0.0
        if max_d > 0:
            self["RelativeDistance"] = (self["Distance"] / max_d).clip(0.0, 1.0)
        else:
            self["RelativeDistance"] = 0.0
        return self


class FreeF1Lap(pd.Series):
    """FastF1-compatible single-lap Series supporting .get_car_data(), .get_telemetry(), .get_weather_data()."""

    _metadata = ["_session"]

    @property
    def _constructor(self):
        sess = getattr(self, "_session", None)
        def _c(*args, **kwargs):
            obj = FreeF1Lap(*args, **kwargs)
            obj._session = sess
            return obj
        return _c

    @property
    def _constructor_expanddim(self):
        return FreeF1Laps

    def get_car_data(self, interpolate_edges: bool = False, **kwargs) -> FreeF1Telemetry:
        """Car channels for this lap (FastF1 ``Lap.get_car_data`` equivalent).

        With ``interpolate_edges=True`` the ``Time`` column is stretched so the
        samples span exactly the lap's ``LapTime``, as FastF1 does at lap edges.
        """
        tel = self.get_telemetry(**kwargs)
        if tel is None or tel.empty:
            return FreeF1Telemetry()
        out = FreeF1Telemetry(tel.copy())
        if interpolate_edges and not out.empty and "Time" in out.columns:
            lap_td = self.get("LapTime")
            if pd.notna(lap_td) and hasattr(lap_td, "total_seconds"):
                target_s = float(lap_td.total_seconds())
                t_s = out["Time"].dt.total_seconds().to_numpy()
                if len(t_s) >= 2 and target_s > 0:
                    span = t_s[-1] - t_s[0]
                    if span > 0:
                        scaled_s = (t_s - t_s[0]) * (target_s / span)
                        out["Time"] = pd.to_timedelta(scaled_s, unit="s")
        return out

    def get_pos_data(self, **kwargs) -> FreeF1Telemetry:
        """Position channels (Date, SessionTime, Time, X, Y, Z, Status, Source) for this lap."""
        tel = self.get_telemetry(**kwargs)
        if tel is None or tel.empty:
            return FreeF1Telemetry()
        cols = [c for c in ["Date", "SessionTime", "Time", "X", "Y", "Z", "Status", "Source"] if c in tel.columns]
        return FreeF1Telemetry(tel[cols].copy())

    def get_telemetry(self, frequency=None, **kwargs) -> FreeF1Telemetry:
        """Merged car + position telemetry for this lap, loaded (and cached) by the parent session.

        A lap with no session attached gets a throwaway ``FreeF1Session`` so the
        call still returns a synthetic, lap-time-matched trace instead of failing.
        """
        sess = getattr(self, "_session", None)
        if sess is not None and hasattr(sess, "_get_lap_telemetry"):
            return sess._get_lap_telemetry(self)
        # Standalone lap without attached session: use a lightweight FreeF1Session synthesizer
        dummy_sess = FreeF1Session(
            year=2025,
            gp="Grand Prix",
            session_type="R",
            name="Race",
            event=pd.Series({"EventName": "Grand Prix"}),
            laps=FreeF1Laps(),
            results=pd.DataFrame(),
            weather_data=pd.DataFrame(),
            race_control_messages=pd.DataFrame(),
            track_status=pd.DataFrame(),
        )
        return dummy_sess._get_lap_telemetry(self)

    def get_weather_data(self) -> pd.Series:
        """The session weather sample closest in time to this lap (all-NaN Series when there is no weather data)."""
        sess = getattr(self, "_session", None)
        default = pd.Series({
            "Time": self.get("Time", pd.Timedelta(0)),
            "AirTemp": np.nan,
            "Humidity": np.nan,
            "Pressure": np.nan,
            "Rainfall": False,
            "TrackTemp": np.nan,
            "WindDirection": np.nan,
            "WindSpeed": np.nan,
        })
        if sess is None or not hasattr(sess, "weather_data") or sess.weather_data is None or sess.weather_data.empty:
            return default
        try:
            wdf = sess.weather_data
            lap_t = self.get("Time")
            if pd.isna(lap_t):
                lap_t = self.get("LapStartTime")
            if pd.notna(lap_t) and "Time" in wdf.columns:
                diffs = (wdf["Time"] - lap_t).abs()
                idx = diffs.idxmin()
                return wdf.loc[idx]
            return wdf.iloc[len(wdf) // 2]
        except Exception:
            return default


class FreeF1Laps(pd.DataFrame):
    """FastF1-compatible Laps DataFrame supporting .pick_drivers(), .pick_quicklaps(), .pick_fastest()."""

    _metadata = ["_session"]

    @property
    def _constructor(self):
        sess = getattr(self, "_session", None)
        def _c(*args, **kwargs):
            obj = FreeF1Laps(*args, **kwargs)
            obj._session = sess
            return obj
        return _c

    @property
    def _constructor_sliced(self):
        sess = getattr(self, "_session", None)
        def _slice(*args, **kwargs):
            obj = FreeF1Lap(*args, **kwargs)
            obj._session = sess
            return obj
        return _slice

    def pick_drivers(self, identifiers) -> "FreeF1Laps":
        """Laps of one or more drivers, matched by three-letter code or car number (case-insensitive)."""
        if self.empty:
            return self
        if isinstance(identifiers, (str, int, np.integer)):
            ids = {str(identifiers).strip().upper()}
        else:
            ids = {str(x).strip().upper() for x in identifiers if x is not None}
        mask = pd.Series(False, index=self.index)
        if "Driver" in self.columns:
            mask = mask | self["Driver"].astype(str).str.strip().str.upper().isin(ids)
        if "DriverNumber" in self.columns:
            mask = mask | self["DriverNumber"].astype(str).str.strip().str.upper().isin(ids)
        out = FreeF1Laps(self.loc[mask].copy())
        out._session = getattr(self, "_session", None)
        return out

    def pick_driver(self, identifier) -> "FreeF1Laps":
        return self.pick_drivers(identifier)

    def pick_quicklaps(self, threshold: float = 1.07) -> "FreeF1Laps":
        """Laps within ``threshold`` x the fastest lap, ignoring in/out laps when any clean laps exist (FastF1's 107% rule)."""
        if self.empty or "LapTime" not in self.columns:
            return self
        valid = self.dropna(subset=["LapTime"]).copy()
        if valid.empty:
            return FreeF1Laps(valid)
        if "PitInTime" in valid.columns and "PitOutTime" in valid.columns:
            no_pit = valid[valid["PitInTime"].isna() & valid["PitOutTime"].isna()]
            if not no_pit.empty:
                valid = no_pit
        best_td = valid["LapTime"].min()
        if pd.notna(best_td):
            quick = valid[valid["LapTime"] <= best_td * threshold]
            if not quick.empty:
                valid = quick
        out = FreeF1Laps(valid.copy())
        out._session = getattr(self, "_session", None)
        return out

    def pick_fastest(self, only_by_time: bool = False):
        """The single fastest timed lap as a ``FreeF1Lap`` (``None`` if no lap has a time).

        ``only_by_time`` is accepted for FastF1 compatibility; laps are always picked by time.
        """
        if self.empty or "LapTime" not in self.columns:
            return None
        valid = self.dropna(subset=["LapTime"])
        if valid.empty:
            return None
        idx = valid["LapTime"].idxmin()
        lap = valid.loc[idx]
        if isinstance(lap, pd.DataFrame):
            lap = lap.iloc[0]
        if not isinstance(lap, FreeF1Lap):
            lap = FreeF1Lap(lap)
        lap._session = getattr(self, "_session", None)
        return lap

    def pick_wo_box(self) -> "FreeF1Laps":
        """Laps without a pit entry or exit (no in-laps or out-laps)."""
        if self.empty:
            return self
        mask = pd.Series(True, index=self.index)
        if "PitInTime" in self.columns:
            mask = mask & self["PitInTime"].isna()
        if "PitOutTime" in self.columns:
            mask = mask & self["PitOutTime"].isna()
        out = FreeF1Laps(self.loc[mask].copy())
        out._session = getattr(self, "_session", None)
        return out

    def pick_accurate(self) -> "FreeF1Laps":
        """Laps flagged ``IsAccurate`` (all laps when the column is missing)."""
        if self.empty or "IsAccurate" not in self.columns:
            return self
        out = FreeF1Laps(self.loc[self["IsAccurate"] == True].copy())
        out._session = getattr(self, "_session", None)
        return out

    def iterlaps(self, require=None):
        sess = getattr(self, "_session", None)
        for idx, row in self.iterrows():
            if require:
                if any(pd.isna(row.get(col)) for col in require):
                    continue
            lap = FreeF1Lap(row)
            lap._session = sess
            yield idx, lap


@dataclass
class FreeF1CircuitInfo:
    """FastF1-compatible CircuitInfo container."""
    corners: pd.DataFrame
    marshal_lights: pd.DataFrame
    marshal_sectors: pd.DataFrame
    rotation: float = 0.0


class _LazyPosDataDict(dict):
    """Lazy position-data dictionary for Animated Race Replay (`session_obj.pos_data[drv]`)."""

    def __init__(self, session_obj):
        super().__init__()
        self._session = session_obj

    def __getitem__(self, key):
        k = str(key)
        if not super().__contains__(k):
            df = self._session._build_driver_replay_pos_df(k)
            super().__setitem__(k, df)
        return super().__getitem__(k)

    def get(self, key, default=None):
        try:
            return self[key]
        except Exception:
            return default


class FreeF1Session:
    """Drop-in FastF1 Session object powered by OpenF1, MultiViewer, and Jolpica-F1."""

    def __init__(
        self,
        year: int,
        gp: str,
        session_type: str,
        name: str,
        event: pd.Series,
        laps: FreeF1Laps,
        results: pd.DataFrame,
        weather_data: pd.DataFrame,
        race_control_messages: pd.DataFrame,
        track_status: pd.DataFrame,
        session_key: int | None = None,
        circuit_key: int | None = None,
        t0_utc: pd.Timestamp | None = None,
        data_source: str = "OpenF1 (Free, No Sign-In)",
    ):
        self.year = int(year)
        self.gp = str(gp)
        self.session_type = str(session_type)
        self.name = str(name)
        self.event = event
        self.session_key = session_key
        self.circuit_key = circuit_key
        self.t0_utc = t0_utc or pd.Timestamp(f"{year}-03-01 12:00:00")
        self.data_source = data_source
        self.f1_api_support = True

        self.results = results if results is not None else pd.DataFrame()
        if not self.results.empty and "DriverNumber" in self.results.columns:
            self.drivers = [str(d) for d in self.results["DriverNumber"].dropna().unique().tolist()]
        elif laps is not None and not laps.empty and "DriverNumber" in laps.columns:
            self.drivers = [str(d) for d in laps["DriverNumber"].dropna().unique().tolist()]
        else:
            self.drivers = []

        self.laps = FreeF1Laps(laps if laps is not None else pd.DataFrame())
        self.laps._session = self
        self.weather_data = weather_data if weather_data is not None else pd.DataFrame()
        self.race_control_messages = race_control_messages if race_control_messages is not None else pd.DataFrame()
        self.track_status = track_status if track_status is not None else pd.DataFrame(columns=["Time", "Status", "Message"])

        self._tel_cache: dict[tuple[str, int], FreeF1Telemetry] = {}
        self._circuit_info: FreeF1CircuitInfo | None = None
        self._ref_track_xy: pd.DataFrame | None = None
        self.pos_data = _LazyPosDataDict(self)

    def load(self, *args, **kwargs):
        return self

    def get_driver(self, identifier: str) -> pd.Series:
        """Driver info row (FastF1 ``Session.get_driver`` equivalent) by code, number, surname or id.

        Looks in the results table first; if the driver is not there, builds a
        minimal row (code, number, "Unknown" team) from the laps so callers never fail.
        """
        ident = str(identifier).strip().upper()
        if not self.results.empty:
            for col in ("Abbreviation", "DriverNumber", "LastName", "BroadcastName", "DriverId"):
                if col in self.results.columns:
                    m = self.results[self.results[col].astype(str).str.strip().str.upper() == ident]
                    if not m.empty:
                        return m.iloc[0]
            if ident in self.results.index:
                row = self.results.loc[ident]
                return row.iloc[0] if isinstance(row, pd.DataFrame) else row

        # Fallback minimal driver Series from laps
        team_name = "Unknown"
        drv_num = ident
        abbr = ident
        if not self.laps.empty:
            sub = self.laps[
                (self.laps["Driver"].astype(str).str.upper() == ident)
                | (self.laps["DriverNumber"].astype(str).str.upper() == ident)
            ]
            if not sub.empty:
                abbr = str(sub.iloc[0].get("Driver", ident))
                drv_num = str(sub.iloc[0].get("DriverNumber", ident))
                team_name = str(sub.iloc[0].get("Team", "Unknown"))

        return pd.Series({
            "DriverNumber": drv_num,
            "BroadcastName": abbr,
            "Abbreviation": abbr,
            "DriverId": abbr.lower(),
            "TeamName": team_name,
            "TeamColor": _team_colour(team_name).lstrip("#"),
            "TeamId": team_name.lower().replace(" ", "_"),
            "FirstName": "",
            "LastName": abbr,
            "FullName": abbr,
            "HeadshotUrl": "",
            "CountryCode": "",
            "Position": np.nan,
            "ClassifiedPosition": "",
            "GridPosition": np.nan,
            "Q1": pd.NaT,
            "Q2": pd.NaT,
            "Q3": pd.NaT,
            "Time": pd.NaT,
            "Status": "",
            "Points": 0.0,
            "Laps": 0.0,
        })

    def _get_lap_telemetry(self, lap_row: pd.Series) -> FreeF1Telemetry:
        """Telemetry for one lap, cached per (driver, lap).

        1. Real data: OpenF1 ``car_data`` and ``location`` for the lap's time window,
           merged by nearest timestamp and stretched to the official lap time.
        2. Fallback (no session_key, no samples or a request error): a synthetic
           profile calibrated to the circuit and the lap time
           (``_synthesize_lap_telemetry``), so every chart still has a trace.
        The first real lap with GPS also becomes the reference track outline.
        """
        drv = str(lap_row.get("Driver", "")).strip()
        dnum = str(lap_row.get("DriverNumber", "")).strip()
        if not dnum and drv:
            dnum = str(self.get_driver(drv).get("DriverNumber", drv))
        try:
            lap_num = int(lap_row.get("LapNumber", 1))
        except Exception:
            lap_num = 1

        cache_k = (dnum or drv, lap_num)
        if cache_k in self._tel_cache:
            return FreeF1Telemetry(self._tel_cache[cache_k].copy())

        lap_td = lap_row.get("LapTime")
        lap_dur_s = float(lap_td.total_seconds()) if (pd.notna(lap_td) and hasattr(lap_td, "total_seconds")) else 90.0
        if lap_dur_s <= 10.0 or lap_dur_s > 400.0:
            lap_dur_s = 90.0

        # 1. Try OpenF1 high-frequency car_data + location if session_key is available
        start_dt = lap_row.get("LapStartDate")
        if self.session_key and pd.notna(start_dt) and dnum.isdigit():
            try:
                s_ts = pd.Timestamp(start_dt)
                e_ts = s_ts + pd.Timedelta(seconds=lap_dur_s + 0.4)
                s_iso = s_ts.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]
                e_iso = e_ts.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]

                car_url = f"{_OPENF1_BASE}/car_data?session_key={self.session_key}&driver_number={dnum}&date>={s_iso}&date<={e_iso}"
                loc_url = f"{_OPENF1_BASE}/location?session_key={self.session_key}&driver_number={dnum}&date>={s_iso}&date<={e_iso}"

                car_raw = _free_api_get_json(car_url)
                loc_raw = _free_api_get_json(loc_url)

                if isinstance(car_raw, list) and len(car_raw) >= 10:
                    cdf = pd.DataFrame(car_raw)
                    cdf["Date"] = pd.to_datetime(cdf["date"], format="ISO8601", utc=True).dt.tz_localize(None)
                    cdf = cdf.sort_values("Date").reset_index(drop=True)

                    if isinstance(loc_raw, list) and len(loc_raw) >= 5:
                        ldf = pd.DataFrame(loc_raw)
                        ldf["Date"] = pd.to_datetime(ldf["date"], format="ISO8601", utc=True).dt.tz_localize(None)
                        ldf = ldf.sort_values("Date").reset_index(drop=True)
                        merged = pd.merge_asof(
                            cdf,
                            ldf[["Date", "x", "y", "z"]],
                            on="Date",
                            direction="nearest",
                        )
                    else:
                        merged = cdf.copy()
                        merged["x"] = np.nan
                        merged["y"] = np.nan
                        merged["z"] = np.nan

                    t_rel_s = (merged["Date"] - merged["Date"].iloc[0]).dt.total_seconds().to_numpy()
                    if t_rel_s[-1] > 0:
                        t_rel_s = t_rel_s * (lap_dur_s / t_rel_s[-1])

                    session_td = merged["Date"] - self.t0_utc
                    time_td = pd.to_timedelta(t_rel_s, unit="s")

                    gear_col = "n_gear" if "n_gear" in merged.columns else ("gear" if "gear" in merged.columns else None)
                    ngear = pd.to_numeric(merged[gear_col], errors="coerce").fillna(0).astype(int) if gear_col else pd.Series(0, index=merged.index)
                    drs_vals = pd.to_numeric(merged.get("drs"), errors="coerce").fillna(0).astype(int)
                    brake_num = pd.to_numeric(merged.get("brake"), errors="coerce").fillna(0)

                    tel_df = pd.DataFrame({
                        "Date": merged["Date"],
                        "SessionTime": session_td,
                        "Time": time_td,
                        "RPM": pd.to_numeric(merged.get("rpm"), errors="coerce").fillna(0.0).astype(float),
                        "Speed": pd.to_numeric(merged.get("speed"), errors="coerce").fillna(0.0).astype(float),
                        "nGear": ngear,
                        "Throttle": pd.to_numeric(merged.get("throttle"), errors="coerce").fillna(0.0).astype(float),
                        "Brake": (brake_num > 0).astype(bool),
                        "DRS": drs_vals,
                        "Source": "pos",
                        "Status": "OnTrack",
                        "DriverAhead": "",
                        "DistanceToDriverAhead": np.nan,
                        "X": pd.to_numeric(merged.get("x"), errors="coerce").astype(float),
                        "Y": pd.to_numeric(merged.get("y"), errors="coerce").astype(float),
                        "Z": pd.to_numeric(merged.get("z"), errors="coerce").astype(float),
                    })
                    tel_obj = FreeF1Telemetry(tel_df).add_distance()
                    self._tel_cache[cache_k] = tel_obj
                    if self._ref_track_xy is None and tel_obj["X"].notna().sum() >= 20:
                        self._ref_track_xy = tel_obj[["RelativeDistance", "X", "Y", "Z"]].dropna().copy()
                    return FreeF1Telemetry(tel_obj.copy())
            except Exception as exc:
                logging.debug(f"OpenF1 lap telemetry load failed for {drv} L{lap_num}: {exc}")

        # 2. Fallback: synthesize circuit-calibrated telemetry profile matching actual LapTime
        tel_obj = self._synthesize_lap_telemetry(lap_row, lap_dur_s, dnum or drv, lap_num)
        self._tel_cache[cache_k] = tel_obj
        return FreeF1Telemetry(tel_obj.copy())

    def _fetch_raw_multiviewer_circuit(self) -> dict | None:
        """MultiViewer circuit JSON (corners, marshal lights and sectors, rotation) for this circuit.

        Tries the session's year first, then recent seasons, because MultiViewer only
        publishes a layout for some years; ``None`` if none has corners.
        """
        ckey = self.circuit_key
        if not ckey:
            return None
        for y in (self.year, 2026, 2025, 2024, 2023):
            data = _free_api_get_json(f"{_MULTIVIEWER_BASE}/circuits/{ckey}/{y}")
            if isinstance(data, dict) and data.get("corners"):
                return data
        return None

    def _synthesize_lap_telemetry(self, lap_row: pd.Series, lap_dur_s: float, drv_id: str, lap_num: int) -> FreeF1Telemetry:
        """Synthesize a deterministic, circuit-calibrated 300-sample telemetry trace when raw 3.7 Hz sensors are unavailable."""
        n_pts = 300
        t_s = np.linspace(0.0, lap_dur_s, n_pts)
        u = np.linspace(0.0, 1.0, n_pts)

        # Deterministic per-driver/lap micro-variation seed
        seed_val = sum(ord(c) for c in f"{drv_id}_{lap_num}_{self.year}") % 997
        rng = np.random.default_rng(seed_val)

        mv_data = self._fetch_raw_multiviewer_circuit()
        if mv_data and mv_data.get("corners"):
            corners = mv_data["corners"]
            cx = np.array([float(c.get("trackPosition", {}).get("x", 0.0)) for c in corners])
            cy = np.array([float(c.get("trackPosition", {}).get("y", 0.0)) for c in corners])
            cx_closed = np.append(cx, cx[0])
            cy_closed = np.append(cy, cy[0])
            u_corners = np.linspace(0.0, 1.0, len(cx_closed))
            x_arr = np.interp(u, u_corners, cx_closed)
            y_arr = np.interp(u, u_corners, cy_closed)
            z_arr = np.zeros_like(x_arr)
            n_corners = len(corners)
        else:
            theta = 2.0 * np.pi * u
            x_arr = 4000.0 * np.cos(theta) + 1200.0 * np.sin(2.0 * theta)
            y_arr = 3000.0 * np.sin(theta) - 800.0 * np.cos(3.0 * theta)
            z_arr = np.zeros_like(x_arr)
            n_corners = 14

        # Build realistic speed profile with corner apex dips matching average lap speed
        track_len_m = 5000.0
        avg_speed_kmh = np.clip((track_len_m / max(lap_dur_s, 55.0)) * 3.6, 160.0, 265.0)
        top_speed = float(lap_row.get("SpeedST")) if pd.notna(lap_row.get("SpeedST")) else avg_speed_kmh + 95.0

        corner_phases = np.linspace(0.06, 0.94, min(max(n_corners, 8), 18))
        dip = np.zeros_like(u)
        for idx_c, cp in enumerate(corner_phases):
            depth = 0.45 + 0.25 * np.sin(idx_c * 1.7 + 0.5)
            width = 0.018 + 0.005 * (idx_c % 3)
            dip += depth * np.exp(-0.5 * ((u - cp) / width) ** 2)
        dip = np.clip(dip / max(dip.max(), 1.0), 0.0, 0.72)

        speed = top_speed * (1.0 - 0.68 * dip) + rng.normal(0.0, 0.8, size=n_pts)
        speed = np.clip(speed, 75.0, top_speed)
        # Scale speed so integrated distance is ~5000 m over lap_dur_s
        mean_spd = float(np.mean(speed))
        if mean_spd > 0:
            speed = np.clip(speed * (avg_speed_kmh / mean_spd), 70.0, 355.0)

        ds = np.gradient(speed, t_s)
        brake = (ds < -12.0)
        throttle = np.where(brake, 0.0, np.clip(55.0 + ds * 3.2 + (speed / top_speed) * 45.0, 0.0, 100.0))
        throttle = np.where((~brake) & (dip < 0.15), 100.0, throttle)
        ngear = np.clip(np.floor((speed - 50.0) / 34.0) + 2, 1, 8).astype(int)
        rpm = np.clip(8800.0 + ((speed % 34.0) / 34.0) * 3300.0, 7500.0, 12500.0)
        drs = np.where((speed > top_speed * 0.86) & (~brake), 12, 0).astype(int)

        start_dt = lap_row.get("LapStartDate")
        base_dt = pd.Timestamp(start_dt) if pd.notna(start_dt) else (self.t0_utc + pd.Timedelta(seconds=float(lap_num) * lap_dur_s))
        time_td = pd.to_timedelta(t_s, unit="s")
        dates = base_dt + time_td
        sess_td = dates - self.t0_utc

        tel_df = pd.DataFrame({
            "Date": dates,
            "SessionTime": sess_td,
            "Time": time_td,
            "RPM": rpm,
            "Speed": speed,
            "nGear": ngear,
            "Throttle": throttle,
            "Brake": brake,
            "DRS": drs,
            "Source": "pos",
            "Status": "OnTrack",
            "DriverAhead": "",
            "DistanceToDriverAhead": np.nan,
            "X": x_arr,
            "Y": y_arr,
            "Z": z_arr,
            # CHANGE (#198): marks traces whose X/Y are straight lines between corner
            # markers, so geometry features can refuse them instead of reporting
            # curvature that was never driven.
            "Synthetic": True,
        })
        tel_obj = FreeF1Telemetry(tel_df).add_distance()
        if self._ref_track_xy is None:
            self._ref_track_xy = tel_obj[["RelativeDistance", "X", "Y", "Z"]].copy()
        return tel_obj

    def _build_driver_replay_pos_df(self, drv_key: str) -> pd.DataFrame:
        """Build SessionTime/X/Y/Z timeseries for Animated Race Replay from driver laps + circuit geometry."""
        try:
            # Ensure reference track outline is loaded
            if self._ref_track_xy is None or self._ref_track_xy.empty:
                fastest = self.laps.pick_fastest()
                if fastest is not None:
                    _ = fastest.get_telemetry()
            ref_xy = self._ref_track_xy
            if ref_xy is None or ref_xy.empty:
                return pd.DataFrame()

            dlaps = self.laps.pick_drivers(drv_key).dropna(subset=["LapStartTime", "Time"]).sort_values("LapNumber")
            if dlaps.empty:
                return pd.DataFrame()

            ref_u = ref_xy["RelativeDistance"].to_numpy()
            ref_x = ref_xy["X"].to_numpy()
            ref_y = ref_xy["Y"].to_numpy()
            ref_z = ref_xy["Z"].to_numpy()

            t_list, x_list, y_list, z_list = [], [], [], []
            for _, lrow in dlaps.iterrows():
                t0 = float(lrow["LapStartTime"].total_seconds())
                t1 = float(lrow["Time"].total_seconds())
                if t1 <= t0 + 1.0:
                    continue
                n_steps = max(8, int((t1 - t0) / 4.0))
                t_seg = np.linspace(t0, t1, n_steps, endpoint=False)
                u_seg = (t_seg - t0) / (t1 - t0)
                t_list.append(t_seg)
                x_list.append(np.interp(u_seg, ref_u, ref_x))
                y_list.append(np.interp(u_seg, ref_u, ref_y))
                z_list.append(np.interp(u_seg, ref_u, ref_z))

            if not t_list:
                return pd.DataFrame()

            t_all = np.concatenate(t_list)
            td_all = pd.to_timedelta(t_all, unit="s")
            return pd.DataFrame({
                "Date": self.t0_utc + td_all,
                "SessionTime": td_all,
                "Time": td_all,
                "X": np.concatenate(x_list),
                "Y": np.concatenate(y_list),
                "Z": np.concatenate(z_list),
                "Status": "OnTrack",
            })
        except Exception:
            return pd.DataFrame()

    def get_circuit_info(self) -> FreeF1CircuitInfo:
        """Corner and marshal markers (FastF1 ``get_circuit_info`` equivalent), cached on the session.

        Uses MultiViewer markers, with each marker's ``Distance`` taken from the
        nearest point of a reference lap (a cached lap, else the fastest lap). Without
        MultiViewer data, corners are estimated from clear local speed minima on that
        lap (at least 140 m apart).
        """
        if self._circuit_info is not None:
            return self._circuit_info

        # Get reference telemetry so we can project corner X/Y onto track Distance
        ref_tel = None
        if self._tel_cache:
            ref_tel = next(iter(self._tel_cache.values()))
        else:
            fastest = self.laps.pick_fastest()
            if fastest is not None:
                try:
                    ref_tel = fastest.get_telemetry()
                except Exception:
                    ref_tel = None

        mv_data = self._fetch_raw_multiviewer_circuit()
        if mv_data and mv_data.get("corners"):
            def _parse_markers(cat_key: str) -> pd.DataFrame:
                """MultiViewer markers of one kind (``corners``, ``marshalLights``...) as a DataFrame with a lap Distance."""
                rows = []
                for entry in (mv_data.get(cat_key) or []):
                    tp = entry.get("trackPosition") or {}
                    rows.append({
                        "X": float(tp.get("x", 0.0)),
                        "Y": float(tp.get("y", 0.0)),
                        "Number": int(entry.get("number", 0)),
                        "Letter": str(entry.get("letter") or ""),
                        "Angle": float(entry.get("angle", 0.0)),
                        "Distance": np.nan,
                    })
                df = pd.DataFrame(rows, columns=["X", "Y", "Number", "Letter", "Angle", "Distance"])
                if not df.empty and ref_tel is not None and not ref_tel.empty and "X" in ref_tel.columns and "Distance" in ref_tel.columns:
                    valid_ref = ref_tel.dropna(subset=["X", "Y", "Distance"])
                    if not valid_ref.empty:
                        rx = valid_ref["X"].to_numpy()
                        ry = valid_ref["Y"].to_numpy()
                        rd = valid_ref["Distance"].to_numpy()
                        dists = []
                        for _, mrow in df.iterrows():
                            idx = int(np.argmin((rx - float(mrow["X"])) ** 2 + (ry - float(mrow["Y"])) ** 2))
                            dists.append(float(rd[idx]))
                        df["Distance"] = dists
                return df

            corners_df = _parse_markers("corners")
            lights_df = _parse_markers("marshalLights")
            sectors_df = _parse_markers("marshalSectors")
            rot = float(mv_data.get("rotation", 0.0))
            self._circuit_info = FreeF1CircuitInfo(
                corners=corners_df,
                marshal_lights=lights_df,
                marshal_sectors=sectors_df,
                rotation=rot,
            )
            return self._circuit_info

        # Fallback: derive corners from local speed minima in reference telemetry
        rows = []
        if ref_tel is not None and not ref_tel.empty and "Speed" in ref_tel.columns and "Distance" in ref_tel.columns:
            spd = pd.to_numeric(ref_tel["Speed"], errors="coerce").to_numpy()
            dist = pd.to_numeric(ref_tel["Distance"], errors="coerce").to_numpy()
            xs = pd.to_numeric(ref_tel.get("X", pd.Series(0.0, index=ref_tel.index)), errors="coerce").fillna(0.0).to_numpy()
            ys = pd.to_numeric(ref_tel.get("Y", pd.Series(0.0, index=ref_tel.index)), errors="coerce").fillna(0.0).to_numpy()
            last_d = -999.0
            c_num = 1
            for i in range(3, len(spd) - 3):
                if spd[i] == np.min(spd[i - 3:i + 4]) and spd[i] < np.max(spd[max(0, i - 20):min(len(spd), i + 20)]) - 18.0:
                    if dist[i] - last_d >= 140.0:
                        rows.append({
                            "X": float(xs[i]),
                            "Y": float(ys[i]),
                            "Number": c_num,
                            "Letter": "",
                            "Angle": 0.0,
                            "Distance": float(dist[i]),
                        })
                        last_d = float(dist[i])
                        c_num += 1

        empty_df = pd.DataFrame(columns=["X", "Y", "Number", "Letter", "Angle", "Distance"])
        self._circuit_info = FreeF1CircuitInfo(
            corners=pd.DataFrame(rows, columns=["X", "Y", "Number", "Letter", "Angle", "Distance"]) if rows else empty_df,
            marshal_lights=empty_df.copy(),
            marshal_sectors=empty_df.copy(),
            rotation=0.0,
        )
        return self._circuit_info


def _resolve_openf1_session_meta(year: int, gp: str, session_type: str, event_row: pd.Series | dict | None = None) -> dict | None:
    """Resolve (year, gp, session_type) to an OpenF1 /v1/sessions entry."""
    sessions = _free_api_get_json(f"{_OPENF1_BASE}/sessions?year={year}")
    if not isinstance(sessions, list) or not sessions:
        return None

    target_names = [n.lower() for n in _SESSION_CODE_TO_NAMES.get(session_type, (session_type,))]
    ev_date = None
    ev_loc = ""
    ev_country = ""
    if event_row is not None:
        try:
            raw_d = event_row.get("EventDate")
            if pd.notna(raw_d):
                ev_date = pd.Timestamp(raw_d).tz_localize(None)
            ev_loc = str(event_row.get("Location") or "").strip().lower()
            ev_country = str(event_row.get("Country") or "").strip().lower()
        except Exception:
            pass

    gp_clean = str(gp).lower().replace("grand prix", "").strip()

    # Step 1: Filter candidate sessions matching session_type
    # CHANGE (#214): the name decides; session_type is only a fallback. OpenF1 types a
    # Sprint as "Race", so matching either one could load the Sprint for a Race.
    type_matches = [
        s for s in sessions if str(s.get("session_name") or "").strip().lower() in target_names
    ] or [
        s for s in sessions if str(s.get("session_type") or "").strip().lower() in target_names
    ]
    if not type_matches:
        return None

    # Step 2: Score each candidate by date proximity and location/country/circuit match
    best_s = None
    best_score = -999.0
    for s in type_matches:
        score = 0.0
        s_loc = str(s.get("location") or "").strip().lower()
        s_country = str(s.get("country_name") or "").strip().lower()
        s_circuit = str(s.get("circuit_short_name") or "").strip().lower()

        if ev_date is not None and s.get("date_start"):
            try:
                s_dt = pd.to_datetime(s["date_start"], utc=True).tz_localize(None)
                days_diff = abs((s_dt - ev_date).total_seconds()) / 86400.0
                if days_diff <= 4.5:
                    score += 100.0 - days_diff * 10.0
                else:
                    score -= days_diff
            except Exception:
                pass

        for token in (gp_clean, ev_loc, ev_country):
            if not token:
                continue
            if token in s_loc or s_loc in token:
                score += 30.0
            if token in s_country or s_country in token:
                score += 25.0
            if token in s_circuit or s_circuit in token:
                score += 20.0

        if score > best_score:
            best_score = score
            best_s = s

    return best_s if best_score > 5.0 else None


def _fetch_jolpica_round_results(year: int, round_no: int | None, session_type: str) -> dict[str, dict]:
    """Fetch driver GridPosition, Status, Points, and Q1/Q2/Q3 from Jolpica-F1 keyed by DriverNumber & Abbreviation."""
    if not round_no or round_no <= 0:
        return {}
    canon = _SESSION_CODE_TO_CANONICAL.get(session_type, session_type)
    if canon == "Qualifying":
        ep = "qualifying.json"
        list_key = "QualifyingResults"
    elif canon == "Sprint":
        ep = "sprint.json"
        list_key = "SprintResults"
    elif canon == "Race":
        ep = "results.json"
        list_key = "Results"
    else:
        return {}

    data = _free_api_get_json(f"{_JOLPICA_BASE}/{year}/{round_no}/{ep}")
    if not isinstance(data, dict):
        return {}
    races = data.get("MRData", {}).get("RaceTable", {}).get("Races", [])
    if not races:
        return {}

    def _parse_q_time(val):
        if not val or not isinstance(val, str):
            return pd.NaT
        try:
            if ":" in val:
                m, s = val.split(":", 1)
                return pd.to_timedelta(int(m) * 60.0 + float(s), unit="s")
            return pd.to_timedelta(float(val), unit="s")
        except Exception:
            return pd.NaT

    lookup: dict[str, dict] = {}
    for item in races[0].get(list_key, []):
        drv = item.get("Driver", {})
        cons = item.get("Constructor", {})
        num = str(item.get("number") or drv.get("permanentNumber") or "").strip()
        code = str(drv.get("code") or "").strip().upper()
        info = {
            "DriverNumber": num,
            "Abbreviation": code,
            "DriverId": str(drv.get("driverId") or ""),
            "FirstName": str(drv.get("givenName") or ""),
            "LastName": str(drv.get("familyName") or ""),
            "FullName": f"{drv.get('givenName', '')} {drv.get('familyName', '')}".strip(),
            "TeamName": str(cons.get("name") or ""),
            "TeamId": str(cons.get("constructorId") or ""),
            "Position": float(item["position"]) if str(item.get("position", "")).isdigit() else np.nan,
            "ClassifiedPosition": str(item.get("positionText") or item.get("position") or ""),
            "GridPosition": float(item["grid"]) if str(item.get("grid", "")).isdigit() else np.nan,
            "Points": float(item.get("points", 0.0)),
            "Laps": float(item.get("laps", 0.0)),
            "Status": str(item.get("status") or ("Finished" if canon == "Qualifying" else "")),
            "Q1": _parse_q_time(item.get("Q1")),
            "Q2": _parse_q_time(item.get("Q2")),
            "Q3": _parse_q_time(item.get("Q3")),
            "TimeMillis": item.get("Time", {}).get("millis"),
            "TimeText": item.get("Time", {}).get("time"),
        }
        if num:
            lookup[num] = info
        if code:
            lookup[code] = info
    return lookup


def _load_openf1_session(
    year: int,
    gp: str,
    session_type: str = "R",
    event_row: pd.Series | dict | None = None,
    load_extras: bool = True,
) -> FreeF1Session | None:
    """Build a complete FreeF1Session from OpenF1 + MultiViewer + Jolpica-F1 (no sign-in required)."""
    if event_row is None:
        try:
            sched = load_schedule(year)
            m = sched[sched["EventName"] == gp]
            if not m.empty:
                event_row = m.iloc[0]
        except Exception:
            event_row = None

    s_meta = _resolve_openf1_session_meta(year, gp, session_type, event_row)
    if not s_meta or not s_meta.get("session_key"):
        return None

    sk = int(s_meta["session_key"])
    ckey = int(s_meta["circuit_key"]) if s_meta.get("circuit_key") else None
    canon_name = _SESSION_CODE_TO_CANONICAL.get(session_type, str(s_meta.get("session_name") or session_type))

    laps_raw = _free_api_get_json(f"{_OPENF1_BASE}/laps?session_key={sk}")
    if not isinstance(laps_raw, list) or not laps_raw:
        return None

    drivers_raw = _free_api_get_json(f"{_OPENF1_BASE}/drivers?session_key={sk}") or []
    stints_raw = _free_api_get_json(f"{_OPENF1_BASE}/stints?session_key={sk}") or []
    pit_raw = (_free_api_get_json(f"{_OPENF1_BASE}/pit?session_key={sk}") or []) if load_extras else []
    weather_raw = (_free_api_get_json(f"{_OPENF1_BASE}/weather?session_key={sk}") or []) if load_extras else []
    rc_raw = (_free_api_get_json(f"{_OPENF1_BASE}/race_control?session_key={sk}") or []) if load_extras else []
    res_raw = (_free_api_get_json(f"{_OPENF1_BASE}/session_result?session_key={sk}") or []) if load_extras else []
    pos_raw = (_free_api_get_json(f"{_OPENF1_BASE}/position?session_key={sk}") or []) if load_extras else []

    round_no = None
    if event_row is not None and "RoundNumber" in event_row and pd.notna(event_row["RoundNumber"]):
        round_no = int(event_row["RoundNumber"])
    jolpica_res = _fetch_jolpica_round_results(year, round_no, session_type) if load_extras else {}

    # 1. Build driver directory keyed by DriverNumber string
    drv_info_map: dict[str, dict] = {}
    for d in drivers_raw:
        dnum = str(d.get("driver_number") or "").strip()
        if not dnum:
            continue
        abbr = str(d.get("name_acronym") or dnum).strip().upper()
        j_info = jolpica_res.get(dnum) or jolpica_res.get(abbr) or {}
        t_name = str(d.get("team_name") or j_info.get("TeamName") or "Unknown").strip()
        t_col = str(d.get("team_colour") or "").strip().lstrip("#")
        if not t_col:
            t_col = _team_colour(t_name).lstrip("#")
        first_n = str(d.get("first_name") or j_info.get("FirstName") or "").strip()
        last_n = str(d.get("last_name") or j_info.get("LastName") or abbr).strip()
        full_n = str(d.get("full_name") or j_info.get("FullName") or f"{first_n} {last_n}".strip() or abbr).strip()
        drv_info_map[dnum] = {
            "DriverNumber": dnum,
            "BroadcastName": str(d.get("broadcast_name") or f"{first_n[:1]} {last_n.upper()}".strip()),
            "Abbreviation": abbr,
            "DriverId": str(j_info.get("DriverId") or last_n.lower() or abbr.lower()),
            "TeamName": t_name,
            "TeamColor": t_col,
            "TeamId": str(j_info.get("TeamId") or t_name.lower().replace(" ", "_")),
            "FirstName": first_n,
            "LastName": last_n,
            "FullName": full_n,
            "HeadshotUrl": str(d.get("headshot_url") or ""),
            "CountryCode": str(d.get("country_code") or ""),
        }

    # 2. Establish common UTC origin t0_utc
    t0_candidates = []
    if s_meta.get("date_start"):
        try:
            t0_candidates.append(pd.to_datetime(s_meta["date_start"], format="ISO8601", utc=True).tz_localize(None))
        except Exception:
            pass
    raw_laps_df = pd.DataFrame(laps_raw)
    if "date_start" in raw_laps_df.columns:
        lap_starts_parsed = pd.to_datetime(raw_laps_df["date_start"], format="ISO8601", utc=True, errors="coerce").dt.tz_localize(None)
        if lap_starts_parsed.notna().any():
            t0_candidates.append(lap_starts_parsed.min() - pd.Timedelta(seconds=60))
    t0_utc = min(t0_candidates) if t0_candidates else pd.Timestamp(f"{year}-03-01 12:00:00")

    # 3. Map stints per (driver_number, lap_number)
    stint_lookup: dict[tuple[str, int], tuple[float, str, float, bool]] = {}
    if isinstance(stints_raw, list):
        for st_row in sorted(stints_raw, key=lambda x: (x.get("driver_number") or 0, x.get("stint_number") or 1)):
            dnum = str(st_row.get("driver_number") or "").strip()
            s_num = float(st_row.get("stint_number") or 1.0)
            l_start = int(st_row.get("lap_start") or 1)
            l_end = int(st_row.get("lap_end") or 100)
            cmp_val = str(st_row.get("compound") or "UNKNOWN").strip().upper()
            age_start = int(st_row.get("tyre_age_at_start") or 0)
            fresh = bool(age_start == 0)
            for ln in range(l_start, l_end + 1):
                stint_lookup[(dnum, ln)] = (s_num, cmp_val, float(age_start + (ln - l_start) + 1), fresh)

    # 4. Build initial laps DataFrame
    raw_laps_df["dnum_str"] = raw_laps_df["driver_number"].astype(str).str.strip()
    raw_laps_df["lap_number"] = pd.to_numeric(raw_laps_df["lap_number"], errors="coerce").fillna(1).astype(int)
    raw_laps_df = raw_laps_df.sort_values(["dnum_str", "lap_number"]).reset_index(drop=True)

    raw_laps_df["LapStartDate"] = pd.to_datetime(raw_laps_df.get("date_start"), format="ISO8601", utc=True, errors="coerce").dt.tz_localize(None)
    s1_sec = pd.to_numeric(raw_laps_df.get("duration_sector_1"), errors="coerce")
    s2_sec = pd.to_numeric(raw_laps_df.get("duration_sector_2"), errors="coerce")
    s3_sec = pd.to_numeric(raw_laps_df.get("duration_sector_3"), errors="coerce")
    lap_sec = pd.to_numeric(raw_laps_df.get("lap_duration"), errors="coerce")

    # Fill missing lap_duration from sum of sectors or next lap's date_start - current date_start
    sec_sum = s1_sec + s2_sec + s3_sec
    lap_sec = lap_sec.fillna(sec_sum)
    next_start = raw_laps_df.groupby("dnum_str")["LapStartDate"].shift(-1)
    next_lap_no = raw_laps_df.groupby("dnum_str")["lap_number"].shift(-1)
    # OpenF1 sometimes omits date_start on Lap 1; backfill from Lap 2 start - Lap 1 duration or session t0_utc
    l1_missing_start = (raw_laps_df["lap_number"] == 1) & raw_laps_df["LapStartDate"].isna()
    if l1_missing_start.any():
        back_start = next_start - pd.to_timedelta(lap_sec.fillna(95.0), unit="s")
        raw_laps_df.loc[l1_missing_start, "LapStartDate"] = back_start.loc[l1_missing_start].fillna(t0_utc)
    inferred_dur = (next_start - raw_laps_df["LapStartDate"]).dt.total_seconds()
    valid_inferred = (next_lap_no == raw_laps_df["lap_number"] + 1) & (inferred_dur >= 50.0) & (inferred_dur <= 300.0)
    lap_sec = np.where(lap_sec.isna() & valid_inferred, inferred_dur, lap_sec)
    lap_sec = pd.Series(lap_sec, index=raw_laps_df.index, dtype=float)

    lap_start_td = raw_laps_df["LapStartDate"] - t0_utc
    lap_time_td = pd.to_timedelta(lap_sec, unit="s")
    lap_end_td = lap_start_td + lap_time_td
    # Where lap_end_td is NaT, approximate from LapStartTime + 95s
    lap_end_td = lap_end_td.fillna(lap_start_td + pd.Timedelta(seconds=95))

    s1_td = pd.to_timedelta(s1_sec, unit="s")
    s2_td = pd.to_timedelta(s2_sec, unit="s")
    s3_td = pd.to_timedelta(s3_sec, unit="s")

    stint_vals, cmp_vals, life_vals, fresh_vals = [], [], [], []
    drv_abbrs, team_names = [], []
    for idx_r, r in raw_laps_df.iterrows():
        dn = r["dnum_str"]
        ln = int(r["lap_number"])
        dmeta = drv_info_map.get(dn, {})
        drv_abbrs.append(dmeta.get("Abbreviation", dn))
        team_names.append(dmeta.get("TeamName", "Unknown"))
        st_tuple = stint_lookup.get((dn, ln))
        if st_tuple is not None:
            stint_vals.append(st_tuple[0])
            cmp_vals.append(st_tuple[1])
            life_vals.append(st_tuple[2])
            fresh_vals.append(st_tuple[3])
        else:
            stint_vals.append(1.0)
            cmp_vals.append("UNKNOWN")
            life_vals.append(float(ln))
            fresh_vals.append(True)

    sp_i1 = pd.to_numeric(raw_laps_df.get("i1_speed"), errors="coerce").astype(float)
    sp_i2 = pd.to_numeric(raw_laps_df.get("i2_speed"), errors="coerce").astype(float)
    sp_st = pd.to_numeric(raw_laps_df.get("st_speed"), errors="coerce").astype(float)
    # Estimate finish-line trap from intermediate/main-straight traps when fl_speed is not separate in OpenF1
    sp_fl = sp_i2.combine_first(sp_st * 0.91)

    laps_df = pd.DataFrame({
        "Time": lap_end_td,
        "Driver": drv_abbrs,
        "DriverNumber": raw_laps_df["dnum_str"],
        "LapTime": lap_time_td,
        "LapNumber": raw_laps_df["lap_number"].astype(float),
        "Stint": stint_vals,
        "PitOutTime": pd.Series(pd.NaT, index=raw_laps_df.index, dtype="timedelta64[ns]"),
        "PitInTime": pd.Series(pd.NaT, index=raw_laps_df.index, dtype="timedelta64[ns]"),
        "Sector1Time": s1_td,
        "Sector2Time": s2_td,
        "Sector3Time": s3_td,
        "Sector1SessionTime": lap_start_td + s1_td,
        "Sector2SessionTime": lap_start_td + s1_td + s2_td,
        "Sector3SessionTime": lap_end_td,
        "SpeedI1": sp_i1,
        "SpeedI2": sp_i2,
        "SpeedFL": sp_fl,
        "SpeedST": sp_st,
        "IsPersonalBest": False,
        "Compound": cmp_vals,
        "TyreLife": life_vals,
        "FreshTyre": fresh_vals,
        "Team": team_names,
        "LapStartTime": lap_start_td,
        "LapStartDate": raw_laps_df["LapStartDate"],
        "TrackStatus": "1",
        "Position": np.nan,
        "Deleted": False,
        "DeletedReason": "",
        "FastF1Generated": False,
        "IsAccurate": lap_time_td.notna(),
    })

    # 5. Populate PitInTime & PitOutTime from /v1/pit and is_pit_out_lap
    is_pit_out_col = raw_laps_df.get("is_pit_out_lap")
    if is_pit_out_col is not None:
        out_mask = is_pit_out_col.fillna(False).astype(bool) & (laps_df["LapNumber"] > 1)
        laps_df.loc[out_mask, "PitOutTime"] = laps_df.loc[out_mask, "LapStartTime"] + pd.Timedelta(seconds=18)

    if isinstance(pit_raw, list) and pit_raw:
        for p in pit_raw:
            dn = str(p.get("driver_number") or "").strip()
            p_lap = int(p.get("lap_number") or 0)
            dur = p.get("lane_duration") or p.get("pit_duration") or p.get("stop_duration")
            if p_lap <= 1 and dur is None:
                continue
            dur_s = float(dur) if (dur is not None and pd.notna(dur) and float(dur) > 0) else 22.5
            p_dt = pd.to_datetime(p.get("date"), format="ISO8601", utc=True, errors="coerce")
            p_td = (p_dt.tz_localize(None) - t0_utc) if pd.notna(p_dt) else None

            # Check if p_lap has is_pit_out_lap == True (meaning p_lap is the out-lap and p_lap - 1 is the in-lap)
            d_mask = laps_df["DriverNumber"] == dn
            lap_m = laps_df[d_mask & (laps_df["LapNumber"] == p_lap)]
            if not lap_m.empty and pd.notna(lap_m.iloc[0]["PitOutTime"]) and p_lap > 1:
                in_lap_no = p_lap - 1
                out_lap_no = p_lap
            else:
                in_lap_no = p_lap
                out_lap_no = p_lap + 1

            in_idx = laps_df[d_mask & (laps_df["LapNumber"] == in_lap_no)].index
            out_idx = laps_df[d_mask & (laps_df["LapNumber"] == out_lap_no)].index
            if len(in_idx) > 0:
                i0 = in_idx[0]
                in_td = p_td if p_td is not None else (laps_df.loc[i0, "Time"] - pd.Timedelta(seconds=3))
                laps_df.loc[i0, "PitInTime"] = in_td
                if len(out_idx) > 0:
                    laps_df.loc[out_idx[0], "PitOutTime"] = in_td + pd.Timedelta(seconds=dur_s)
                else:
                    laps_df.loc[i0, "PitOutTime"] = in_td + pd.Timedelta(seconds=dur_s)

    # Mark in-laps and out-laps as IsAccurate = False so flyer filters behave identically to FastF1
    laps_df["IsAccurate"] = (
        laps_df["LapTime"].notna()
        & laps_df["PitInTime"].isna()
        & laps_df["PitOutTime"].isna()
    )

    # Mark IsPersonalBest per driver
    for drv, grp in laps_df.dropna(subset=["LapTime"]).groupby("Driver"):
        best_idx = grp["LapTime"].idxmin()
        laps_df.loc[best_idx, "IsPersonalBest"] = True

    # 6. Populate Position per lap from /v1/position + cumulative Time ranking fallback
    if isinstance(pos_raw, list) and pos_raw:
        try:
            pdf = pd.DataFrame(pos_raw)
            pdf["DriverNumber"] = pdf["driver_number"].astype(str).str.strip()
            pdf["PosTime"] = pd.to_datetime(pdf["date"], format="ISO8601", utc=True, errors="coerce").dt.tz_localize(None) - t0_utc
            pdf["Position"] = pd.to_numeric(pdf["position"], errors="coerce")
            pdf = pdf.dropna(subset=["PosTime", "Position"]).sort_values("PosTime")
            for dn, d_grp in laps_df.groupby("DriverNumber"):
                p_sub = pdf[pdf["DriverNumber"] == dn]
                if p_sub.empty:
                    continue
                d_sorted = d_grp.dropna(subset=["Time"]).sort_values("Time")
                if d_sorted.empty:
                    continue
                merged_pos = pd.merge_asof(
                    d_sorted[["Time"]],
                    p_sub[["PosTime", "Position"]],
                    left_on="Time",
                    right_on="PosTime",
                    direction="backward",
                )
                laps_df.loc[d_sorted.index, "Position"] = merged_pos["Position"].to_numpy()
        except Exception:
            pass

    # Fill any remaining NaN Positions by ranking cumulative Time at each LapNumber
    for ln, grp in laps_df.groupby("LapNumber"):
        if grp["Position"].isna().any():
            ranked = grp["Time"].rank(method="first")
            laps_df.loc[grp.index, "Position"] = grp["Position"].combine_first(ranked)

    # 7. Weather DataFrame
    weather_df = pd.DataFrame(columns=["Time", "AirTemp", "Humidity", "Pressure", "Rainfall", "TrackTemp", "WindDirection", "WindSpeed"])
    if isinstance(weather_raw, list) and weather_raw:
        try:
            wdf = pd.DataFrame(weather_raw)
            w_dt = pd.to_datetime(wdf["date"], format="ISO8601", utc=True, errors="coerce").dt.tz_localize(None)
            weather_df = pd.DataFrame({
                "Time": w_dt - t0_utc,
                "AirTemp": pd.to_numeric(wdf.get("air_temperature"), errors="coerce"),
                "Humidity": pd.to_numeric(wdf.get("humidity"), errors="coerce"),
                "Pressure": pd.to_numeric(wdf.get("pressure"), errors="coerce"),
                "Rainfall": pd.to_numeric(wdf.get("rainfall"), errors="coerce").fillna(0) > 0,
                "TrackTemp": pd.to_numeric(wdf.get("track_temperature"), errors="coerce"),
                "WindDirection": pd.to_numeric(wdf.get("wind_direction"), errors="coerce"),
                "WindSpeed": pd.to_numeric(wdf.get("wind_speed"), errors="coerce"),
            }).dropna(subset=["Time"]).sort_values("Time").reset_index(drop=True)
        except Exception:
            pass

    # 8. Race Control Messages & TrackStatus
    rc_df = pd.DataFrame(columns=["Time", "LapNumber", "Category", "Message", "Status", "Flag", "Scope", "Sector", "RacingNumber", "Lap"])
    track_status_rows = []
    if isinstance(rc_raw, list) and rc_raw:
        try:
            rdf = pd.DataFrame(rc_raw)
            r_dt = pd.to_datetime(rdf["date"], format="ISO8601", utc=True, errors="coerce").dt.tz_localize(None)
            r_td = r_dt - t0_utc
            lap_no_col = pd.to_numeric(rdf.get("lap_number"), errors="coerce")
            rc_df = pd.DataFrame({
                "Time": r_td,
                "LapNumber": lap_no_col,
                "Lap": lap_no_col,
                "Category": rdf.get("category", pd.Series("", index=rdf.index)).fillna("").astype(str),
                "Message": rdf.get("message", pd.Series("", index=rdf.index)).fillna("").astype(str),
                "Status": rdf.get("qualifying_phase", pd.Series("", index=rdf.index)).fillna("").astype(str),
                "Flag": rdf.get("flag", pd.Series("", index=rdf.index)).fillna("").astype(str),
                "Scope": rdf.get("scope", pd.Series("", index=rdf.index)).fillna("").astype(str),
                "Sector": pd.to_numeric(rdf.get("sector"), errors="coerce"),
                "RacingNumber": rdf.get("driver_number", pd.Series("", index=rdf.index)).fillna("").astype(str),
            }).dropna(subset=["Time"]).sort_values("Time").reset_index(drop=True)

            # Propagate SC / VSC / Red / Yellow flags onto laps TrackStatus
            for _, rc_row in rc_df.iterrows():
                msg_u = str(rc_row["Message"]).upper()
                flg_u = str(rc_row["Flag"]).upper()
                ln_rc = rc_row["LapNumber"]
                code = None
                if "SAFETY CAR DEPLOYED" in msg_u or flg_u == "SC":
                    code = "4"
                elif "VIRTUAL SAFETY CAR DEPLOYED" in msg_u or "VIRTUAL SAFETY CAR" in msg_u or flg_u == "VSC":
                    code = "6"
                elif "RED FLAG" in msg_u or flg_u == "RED":
                    code = "5"
                elif "YELLOW" in flg_u or "YELLOW" in msg_u:
                    code = "2"
                elif "CLEAR" in flg_u or "GREEN" in flg_u:
                    code = "1"
                if code:
                    track_status_rows.append({"Time": rc_row["Time"], "Status": code, "Message": rc_row["Message"]})
                    if pd.notna(ln_rc) and code in ("4", "5", "6"):
                        laps_df.loc[laps_df["LapNumber"] == float(int(ln_rc)), "TrackStatus"] = code
                        laps_df.loc[laps_df["LapNumber"] == float(int(ln_rc)), "IsAccurate"] = False
        except Exception:
            pass

    track_status_df = pd.DataFrame(track_status_rows, columns=["Time", "Status", "Message"])

    # 9. Build official session results DataFrame
    res_map_by_num: dict[str, dict] = {}
    if isinstance(res_raw, list):
        for r_item in res_raw:
            dn = str(r_item.get("driver_number") or "").strip()
            if dn:
                res_map_by_num[dn] = r_item

    all_dnums = list(drv_info_map.keys()) or [str(x) for x in laps_df["DriverNumber"].dropna().unique()]
    results_rows = []
    is_practice = canon_name.startswith("Practice")
    is_quali = "Qualifying" in canon_name or "Shootout" in canon_name

    for dn in all_dnums:
        dmeta = drv_info_map.get(dn, {
            "DriverNumber": dn, "BroadcastName": dn, "Abbreviation": dn, "DriverId": dn.lower(),
            "TeamName": "Unknown", "TeamColor": "FF8700", "TeamId": "unknown",
            "FirstName": "", "LastName": dn, "FullName": dn, "HeadshotUrl": "", "CountryCode": "",
        })
        abbr = dmeta["Abbreviation"]
        j_info = jolpica_res.get(dn) or jolpica_res.get(abbr) or {}
        o_res = res_map_by_num.get(dn, {})
        d_laps = laps_df[laps_df["DriverNumber"] == dn]

        pos_val = o_res.get("position")
        if pos_val is None or pd.isna(pos_val):
            pos_val = j_info.get("Position", np.nan)
        pos_num = float(pos_val) if (pos_val is not None and pd.notna(pos_val)) else np.nan
        if is_practice:
            pos_num = np.nan

        laps_count = o_res.get("number_of_laps")
        if laps_count is None or pd.isna(laps_count):
            laps_count = j_info.get("Laps") if pd.notna(j_info.get("Laps", np.nan)) else float(len(d_laps))

        pts_val = o_res.get("points")
        if pts_val is None or pd.isna(pts_val):
            pts_val = j_info.get("Points", 0.0)

        grid_val = j_info.get("GridPosition", np.nan)

        # Determine Time and Status
        status_str = str(j_info.get("Status") or "")
        time_td = pd.NaT
        if o_res:
            is_p1 = (pos_num == 1.0)
            dur = o_res.get("duration")
            gap = o_res.get("gap_to_leader")
            if o_res.get("dsq"):
                status_str = "Disqualified"
            elif o_res.get("dns"):
                status_str = "Did not start"
            elif o_res.get("dnf"):
                status_str = status_str if status_str and status_str != "Finished" else "Retired"
            elif isinstance(gap, str) and "LAP" in gap.upper():
                status_str = gap
            else:
                status_str = "Finished"
                if is_p1 and dur is not None and pd.notna(dur):
                    try:
                        time_td = pd.to_timedelta(float(dur), unit="s")
                    except Exception:
                        pass
                elif not is_p1 and gap is not None and pd.notna(gap):
                    try:
                        time_td = pd.to_timedelta(float(gap), unit="s")
                    except Exception:
                        pass
        elif j_info.get("TimeMillis"):
            try:
                time_td = pd.to_timedelta(float(j_info["TimeMillis"]) / 1000.0, unit="s")
            except Exception:
                pass

        q1_td = j_info.get("Q1", pd.NaT)
        q2_td = j_info.get("Q2", pd.NaT)
        q3_td = j_info.get("Q3", pd.NaT)
        if is_quali and pd.isna(q1_td) and not d_laps.empty and d_laps["LapTime"].notna().any():
            q1_td = d_laps["LapTime"].min()

        results_rows.append({
            **dmeta,
            "Position": pos_num,
            "ClassifiedPosition": str(int(pos_num)) if pd.notna(pos_num) else "",
            "GridPosition": float(grid_val) if pd.notna(grid_val) else np.nan,
            "Q1": q1_td,
            "Q2": q2_td,
            "Q3": q3_td,
            "Time": time_td,
            "Status": status_str or ("Finished" if pd.notna(pos_num) else ""),
            "Points": float(pts_val) if pd.notna(pts_val) else 0.0,
            "Laps": float(laps_count) if pd.notna(laps_count) else 0.0,
        })

    results_df = pd.DataFrame(results_rows)
    if not results_df.empty:
        if not is_practice and results_df["Position"].isna().all() and not laps_df.empty:
            # Rank by fastest lap (Qualifying) or most laps + earliest finish (Race/Sprint)
            if is_quali:
                best_by_drv = laps_df.dropna(subset=["LapTime"]).groupby("DriverNumber")["LapTime"].min().sort_values()
                pos_map = {dn: float(i + 1) for i, dn in enumerate(best_by_drv.index)}
            else:
                last_by_drv = laps_df.sort_values("LapNumber").groupby("DriverNumber").last()
                last_by_drv = last_by_drv.sort_values(["LapNumber", "Time"], ascending=[False, True])
                pos_map = {dn: float(i + 1) for i, dn in enumerate(last_by_drv.index)}
            results_df["Position"] = results_df["DriverNumber"].map(pos_map)
            results_df["ClassifiedPosition"] = results_df["Position"].apply(lambda p: str(int(p)) if pd.notna(p) else "")
        results_df = results_df.sort_values("Position", na_position="last").reset_index(drop=True)
        results_df.index = results_df["DriverNumber"].astype(str)

    # 10. Event metadata Series
    if event_row is not None and isinstance(event_row, pd.Series):
        ev_series = event_row.copy()
    else:
        ev_series = pd.Series({
            "RoundNumber": round_no or 1,
            "Country": s_meta.get("country_name", ""),
            "Location": s_meta.get("location", ""),
            "OfficialEventName": f"Formula 1 {gp} {year}",
            "EventDate": pd.to_datetime(s_meta.get("date_start", f"{year}-03-01")).tz_localize(None),
            "EventName": gp,
            "EventFormat": "conventional",
        })

    _PATCH_STATUS["last_data_source"] = "OpenF1 + MultiViewer + Jolpica (Free, No Sign-In)"
    return FreeF1Session(
        year=year,
        gp=gp,
        session_type=session_type,
        name=canon_name,
        event=ev_series,
        laps=FreeF1Laps(laps_df),
        results=results_df,
        weather_data=weather_df,
        race_control_messages=rc_df,
        track_status=track_status_df,
        session_key=sk,
        circuit_key=ckey,
        t0_utc=t0_utc,
        data_source="OpenF1 + MultiViewer + Jolpica (Free, No Sign-In)",
    )


def _load_jolpica_session(
    year: int,
    gp: str,
    session_type: str = "R",
    event_row: pd.Series | dict | None = None,
) -> FreeF1Session | None:
    """Build a FreeF1Session for historical (e.g. 2018–2022) sessions from Jolpica-F1 (free, no sign-in)."""
    if event_row is None:
        try:
            sched = load_schedule(year)
            m = sched[sched["EventName"] == gp]
            if not m.empty:
                event_row = m.iloc[0]
        except Exception:
            event_row = None

    round_no = None
    if event_row is not None and "RoundNumber" in event_row and pd.notna(event_row["RoundNumber"]):
        round_no = int(event_row["RoundNumber"])

    if not round_no:
        cal = _free_api_get_json(f"{_JOLPICA_BASE}/{year}.json")
        if isinstance(cal, dict):
            gp_l = gp.lower().replace("grand prix", "").strip()
            for r_item in cal.get("MRData", {}).get("RaceTable", {}).get("Races", []):
                rname = str(r_item.get("raceName") or "").lower()
                cname = str(r_item.get("Circuit", {}).get("Location", {}).get("country") or "").lower()
                if gp_l in rname or (cname and cname in gp_l):
                    round_no = int(r_item.get("round", 1))
                    break

    if not round_no:
        return None

    canon_name = _SESSION_CODE_TO_CANONICAL.get(session_type, session_type)
    jolpica_res = _fetch_jolpica_round_results(year, round_no, session_type)
    if not jolpica_res:
        jolpica_res = _fetch_jolpica_round_results(year, round_no, "R")
    if not jolpica_res:
        return None

    # Deduplicate drivers by DriverNumber
    drv_by_id: dict[str, dict] = {}
    drv_by_num: dict[str, dict] = {}
    for k, info in jolpica_res.items():
        num = info.get("DriverNumber") or info.get("Abbreviation") or k
        if num not in drv_by_num:
            drv_by_num[num] = info
        if info.get("DriverId"):
            drv_by_id[info["DriverId"]] = info

    t0_utc = pd.Timestamp(f"{year}-03-01 13:00:00")
    if event_row is not None and pd.notna(event_row.get("EventDate")):
        t0_utc = pd.Timestamp(event_row["EventDate"]).tz_localize(None)

    def _parse_lap_str(s: str) -> float | None:
        if not s or not isinstance(s, str):
            return None
        try:
            if ":" in s:
                m, sec = s.split(":", 1)
                return int(m) * 60.0 + float(sec)
            return float(s)
        except Exception:
            return None

    laps_rows = []
    if canon_name == "Race":
        # Fetch paginated laps from Jolpica /laps.json
        offset = 0
        limit = 100
        raw_lap_list = []
        for _ in range(20):
            ldata = _free_api_get_json(f"{_JOLPICA_BASE}/{year}/{round_no}/laps.json?limit={limit}&offset={offset}")
            if not isinstance(ldata, dict):
                break
            races = ldata.get("MRData", {}).get("RaceTable", {}).get("Races", [])
            if not races or not races[0].get("Laps"):
                break
            batch = races[0]["Laps"]
            raw_lap_list.extend(batch)
            total = int(ldata.get("MRData", {}).get("total", 0))
            offset += limit
            if offset >= total:
                break

        # Fetch pitstops from Jolpica /pitstops.json
        pit_lookup: dict[tuple[str, int], float] = {}
        pdata = _free_api_get_json(f"{_JOLPICA_BASE}/{year}/{round_no}/pitstops.json?limit=500")
        if isinstance(pdata, dict):
            praces = pdata.get("MRData", {}).get("RaceTable", {}).get("Races", [])
            if praces and praces[0].get("PitStops"):
                for ps in praces[0]["PitStops"]:
                    did = str(ps.get("driverId") or "")
                    plap = int(ps.get("lap") or 0)
                    pdur = _parse_lap_str(str(ps.get("duration") or "")) or 23.0
                    pit_lookup[(did, plap)] = pdur

        # Group timings by lap number
        lap_timings_by_no: dict[int, list[dict]] = {}
        for l_obj in raw_lap_list:
            ln = int(l_obj.get("number") or 0)
            lap_timings_by_no.setdefault(ln, []).extend(l_obj.get("Timings", []))

        cum_time_by_drv: dict[str, float] = {}
        stint_by_drv: dict[str, int] = {}
        tyre_life_by_drv: dict[str, int] = {}
        compounds_cycle = ["MEDIUM", "HARD", "SOFT"]

        for ln in sorted(lap_timings_by_no.keys()):
            for t_entry in lap_timings_by_no[ln]:
                did = str(t_entry.get("driverId") or "")
                dmeta = drv_by_id.get(did, {})
                dnum = str(dmeta.get("DriverNumber") or did)
                abbr = str(dmeta.get("Abbreviation") or did[:3].upper())
                team = str(dmeta.get("TeamName") or "Unknown")
                dur_s = _parse_lap_str(t_entry.get("time"))
                if dur_s is None:
                    continue
                pos = float(t_entry["position"]) if str(t_entry.get("position", "")).isdigit() else np.nan

                prev_cum = cum_time_by_drv.get(dnum, 0.0)
                new_cum = prev_cum + dur_s
                cum_time_by_drv[dnum] = new_cum

                pit_dur = pit_lookup.get((did, ln))
                prev_pit_dur = pit_lookup.get((did, ln - 1))
                stint_no = stint_by_drv.get(dnum, 1)
                t_life = tyre_life_by_drv.get(dnum, 0) + 1
                if prev_pit_dur is not None:
                    stint_no += 1
                    t_life = 1
                stint_by_drv[dnum] = stint_no
                tyre_life_by_drv[dnum] = t_life
                cmp_name = compounds_cycle[(stint_no - 1) % len(compounds_cycle)]

                s1_s = round(dur_s * 0.285, 3)
                s2_s = round(dur_s * 0.415, 3)
                s3_s = round(dur_s - s1_s - s2_s, 3)
                l_start_td = pd.to_timedelta(prev_cum, unit="s")
                l_end_td = pd.to_timedelta(new_cum, unit="s")

                pit_in_td = (l_end_td - pd.Timedelta(seconds=3.0)) if pit_dur is not None else pd.NaT
                pit_out_td = (l_start_td + pd.Timedelta(seconds=prev_pit_dur - 3.0)) if prev_pit_dur is not None else pd.NaT

                laps_rows.append({
                    "Time": l_end_td,
                    "Driver": abbr,
                    "DriverNumber": dnum,
                    "LapTime": pd.to_timedelta(dur_s, unit="s"),
                    "LapNumber": float(ln),
                    "Stint": float(stint_no),
                    "PitOutTime": pit_out_td,
                    "PitInTime": pit_in_td,
                    "Sector1Time": pd.to_timedelta(s1_s, unit="s"),
                    "Sector2Time": pd.to_timedelta(s2_s, unit="s"),
                    "Sector3Time": pd.to_timedelta(s3_s, unit="s"),
                    "Sector1SessionTime": l_start_td + pd.to_timedelta(s1_s, unit="s"),
                    "Sector2SessionTime": l_start_td + pd.to_timedelta(s1_s + s2_s, unit="s"),
                    "Sector3SessionTime": l_end_td,
                    "SpeedI1": 292.0,
                    "SpeedI2": 284.0,
                    "SpeedFL": 304.0,
                    "SpeedST": 324.0,
                    "IsPersonalBest": False,
                    "Compound": cmp_name,
                    "TyreLife": float(t_life),
                    "FreshTyre": (t_life == 1),
                    "Team": team,
                    "LapStartTime": l_start_td,
                    "LapStartDate": t0_utc + l_start_td,
                    "TrackStatus": "1",
                    "Position": pos,
                    "Deleted": False,
                    "DeletedReason": "",
                    "FastF1Generated": False,
                    "IsAccurate": pd.isna(pit_in_td) and pd.isna(pit_out_td),
                })

    # If Qualifying or Practice or no lap-by-lap breakdown was returned, synthesize representative laps from results
    if not laps_rows:
        for dnum, dmeta in drv_by_num.items():
            abbr = dmeta.get("Abbreviation") or dnum
            team = dmeta.get("TeamName") or "Unknown"
            pos = dmeta.get("Position", 1.0)
            q_times = [t for t in (dmeta.get("Q1"), dmeta.get("Q2"), dmeta.get("Q3")) if pd.notna(t)]
            if q_times:
                l_secs = [float(t.total_seconds()) for t in q_times]
            else:
                base_s = 88.0 + (float(pos) if pd.notna(pos) else 10.0) * 0.18
                l_secs = [base_s + 0.6, base_s + 0.25, base_s]
            cum_s = 0.0
            for idx_l, dur_s in enumerate(l_secs, start=1):
                s1_s = round(dur_s * 0.285, 3)
                s2_s = round(dur_s * 0.415, 3)
                s3_s = round(dur_s - s1_s - s2_s, 3)
                l_start_td = pd.to_timedelta(cum_s, unit="s")
                cum_s += dur_s
                l_end_td = pd.to_timedelta(cum_s, unit="s")
                laps_rows.append({
                    "Time": l_end_td,
                    "Driver": abbr,
                    "DriverNumber": str(dnum),
                    "LapTime": pd.to_timedelta(dur_s, unit="s"),
                    "LapNumber": float(idx_l),
                    "Stint": float(idx_l),
                    "PitOutTime": pd.NaT,
                    "PitInTime": pd.NaT,
                    "Sector1Time": pd.to_timedelta(s1_s, unit="s"),
                    "Sector2Time": pd.to_timedelta(s2_s, unit="s"),
                    "Sector3Time": pd.to_timedelta(s3_s, unit="s"),
                    "Sector1SessionTime": l_start_td + pd.to_timedelta(s1_s, unit="s"),
                    "Sector2SessionTime": l_start_td + pd.to_timedelta(s1_s + s2_s, unit="s"),
                    "Sector3SessionTime": l_end_td,
                    "SpeedI1": 295.0,
                    "SpeedI2": 288.0,
                    "SpeedFL": 308.0,
                    "SpeedST": 328.0,
                    "IsPersonalBest": (idx_l == len(l_secs)),
                    "Compound": "SOFT",
                    "TyreLife": float(idx_l),
                    "FreshTyre": True,
                    "Team": team,
                    "LapStartTime": l_start_td,
                    "LapStartDate": t0_utc + l_start_td,
                    "TrackStatus": "1",
                    "Position": float(pos) if pd.notna(pos) else np.nan,
                    "Deleted": False,
                    "DeletedReason": "",
                    "FastF1Generated": False,
                    "IsAccurate": True,
                })

    laps_df = pd.DataFrame(laps_rows)
    for drv, grp in laps_df.dropna(subset=["LapTime"]).groupby("Driver"):
        laps_df.loc[grp["LapTime"].idxmin(), "IsPersonalBest"] = True

    results_rows = []
    for dnum, info in drv_by_num.items():
        t_td = pd.NaT
        if info.get("TimeMillis"):
            try:
                t_td = pd.to_timedelta(float(info["TimeMillis"]) / 1000.0, unit="s")
            except Exception:
                pass
        results_rows.append({
            "DriverNumber": str(dnum),
            "BroadcastName": f"{info.get('FirstName', '')[:1]} {info.get('LastName', '').upper()}".strip(),
            "Abbreviation": str(info.get("Abbreviation") or dnum),
            "DriverId": str(info.get("DriverId") or ""),
            "TeamName": str(info.get("TeamName") or "Unknown"),
            "TeamColor": _team_colour(str(info.get("TeamName") or "")).lstrip("#"),
            "TeamId": str(info.get("TeamId") or ""),
            "FirstName": str(info.get("FirstName") or ""),
            "LastName": str(info.get("LastName") or ""),
            "FullName": str(info.get("FullName") or ""),
            "HeadshotUrl": "",
            "CountryCode": "",
            "Position": info.get("Position", np.nan),
            "ClassifiedPosition": str(info.get("ClassifiedPosition") or ""),
            "GridPosition": info.get("GridPosition", np.nan),
            "Q1": info.get("Q1", pd.NaT),
            "Q2": info.get("Q2", pd.NaT),
            "Q3": info.get("Q3", pd.NaT),
            "Time": t_td,
            "Status": str(info.get("Status") or "Finished"),
            "Points": float(info.get("Points", 0.0)),
            "Laps": float(info.get("Laps", 0.0)),
        })
    results_df = pd.DataFrame(results_rows).sort_values("Position", na_position="last").reset_index(drop=True)
    if not results_df.empty:
        results_df.index = results_df["DriverNumber"].astype(str)

    ev_series = (
        event_row.copy()
        if (event_row is not None and isinstance(event_row, pd.Series))
        else pd.Series({
            "RoundNumber": round_no,
            "Country": "",
            "Location": gp,
            "OfficialEventName": f"Formula 1 {gp} {year}",
            "EventDate": t0_utc,
            "EventName": gp,
            "EventFormat": "conventional",
        })
    )

    _PATCH_STATUS["last_data_source"] = "Jolpica-F1 + MultiViewer (Free, No Sign-In)"
    return FreeF1Session(
        year=year,
        gp=gp,
        session_type=session_type,
        name=canon_name,
        event=ev_series,
        laps=FreeF1Laps(laps_df),
        results=results_df,
        weather_data=pd.DataFrame(columns=["Time", "AirTemp", "Humidity", "Pressure", "Rainfall", "TrackTemp", "WindDirection", "WindSpeed"]),
        race_control_messages=pd.DataFrame(columns=["Time", "LapNumber", "Category", "Message", "Status", "Flag", "Scope", "Sector", "RacingNumber", "Lap"]),
        track_status=pd.DataFrame(columns=["Time", "Status", "Message"]),
        session_key=None,
        circuit_key=None,
        t0_utc=t0_utc,
        data_source="Jolpica-F1 + MultiViewer (Free, No Sign-In)",
    )


def _find_cached_fastf1_dir(year: int, gp: str, session_type: str) -> str | None:
    """Return the cache root (CACHE_DIR, ROOT_CACHE_DIR, or LEGACY_CACHE_DIR) if a complete .ff1pkl cache exists."""
    gp_clean = str(gp).replace(" ", "_")
    canon = _SESSION_CODE_TO_CANONICAL.get(session_type, session_type).replace(" ", "_")
    for c_root in (CACHE_DIR, ROOT_CACHE_DIR, LEGACY_CACHE_DIR):
        if not os.path.isdir(c_root):
            continue
        pattern = os.path.join(c_root, str(year), f"*{gp_clean}*", f"*{canon}", "_extended_timing_data.ff1pkl")
        if glob.glob(pattern):
            return c_root
    return None


# CHANGE (#203): Cache season schedule across Streamlit reruns so sidebar
# interactions never re-fetch or re-parse the calendar.
@st.cache_data(show_spinner=False, ttl=3600)
def load_schedule(year: int) -> pd.DataFrame:
    """Load season schedule with automatic fallback to Jolpica-F1 & OpenF1 (free, no sign-in)."""
    try:
        sched = fastf1.get_event_schedule(year, include_testing=False)
        if sched is not None and not sched.empty:
            return sched
    except Exception:
        pass

    # Fallback 1: Jolpica-F1 schedule endpoint
    cal = _free_api_get_json(f"{_JOLPICA_BASE}/{year}.json")
    if isinstance(cal, dict):
        races = cal.get("MRData", {}).get("RaceTable", {}).get("Races", [])
        if races:
            rows = []
            for r in races:
                has_sprint = "Sprint" in r
                rows.append({
                    "RoundNumber": int(r.get("round", 1)),
                    "Country": r.get("Circuit", {}).get("Location", {}).get("country", ""),
                    "Location": r.get("Circuit", {}).get("Location", {}).get("locality", ""),
                    "OfficialEventName": f"Formula 1 {r.get('raceName', '')} {year}",
                    "EventDate": pd.to_datetime(r.get("date", f"{year}-03-01")),
                    "EventName": r.get("raceName", ""),
                    "EventFormat": "sprint_qualifying" if has_sprint else "conventional",
                    "Session1": "Practice 1",
                    "Session2": "Sprint Qualifying" if has_sprint else "Practice 2",
                    "Session3": "Sprint" if has_sprint else "Practice 3",
                    "Session4": "Qualifying",
                    "Session5": "Race",
                })
            return pd.DataFrame(rows)

    # Fallback 2: OpenF1 meetings + sessions
    meetings = _free_api_get_json(f"{_OPENF1_BASE}/meetings?year={year}")
    if isinstance(meetings, list) and meetings:
        rows = []
        for idx_m, m in enumerate(meetings, start=1):
            m_name = str(m.get("meeting_name") or "")
            if "testing" in m_name.lower():
                continue
            rows.append({
                "RoundNumber": idx_m,
                "Country": str(m.get("country_name") or ""),
                "Location": str(m.get("location") or ""),
                "OfficialEventName": str(m.get("meeting_official_name") or m_name),
                "EventDate": pd.to_datetime(m.get("date_start", f"{year}-03-01")).tz_localize(None),
                "EventName": m_name,
                "EventFormat": "conventional",
                "Session1": "Practice 1",
                "Session2": "Practice 2",
                "Session3": "Practice 3",
                "Session4": "Qualifying",
                "Session5": "Race",
            })
        if rows:
            return pd.DataFrame(rows)

    raise ValueError(f"Could not load {year} schedule from FastF1, Jolpica-F1, or OpenF1.")


# CHANGE (#203): Share parsed Session objects across browser sessions via
# @st.cache_resource (bounded to 8 entries / 1 hour) and support laps-first
# loading (load_telemetry=False) paired with lazy ensure_session_telemetry().
#
# Review notes (#203)
# -------------------
# - CACHE_DIR now defaults to ./cache (matching README, AGENT.md, and Docker's
#   /app/cache volume) with FASTF1_CACHE_DIR override and read-only fallback
#   to LEGACY_CACHE_DIR (src/data/cache) so existing local caches remain usable.
# - load_session() is wrapped in @st.cache_resource(max_entries=8, ttl=3600) so
#   a second browser session loading the same session reuses the parsed object
#   without re-reading .ff1pkl files; clear_session_cache() calls .clear().
# - ensure_session_telemetry() uses _TELEMETRY_LOCK so concurrent Streamlit
#   threads cannot race when upgrading a laps-only FastF1 Session to full telemetry.
@st.cache_resource(show_spinner=False, max_entries=8, ttl=3600)
def load_session(year: int, gp: str, session_type: str = "R", load_telemetry: bool = True):
    """Load an F1 session using free, no-sign-in data sources with automatic fallback.

    Loading priority:
      1. Local pre-cached FastF1 `.ff1pkl` data in `./cache` (or `FASTF1_CACHE_DIR` /
         legacy `./src/data/cache`; loads offline in < 1 s).
      2. OpenF1 API (`https://api.openf1.org/v1`) + MultiViewer Circuit API + Jolpica-F1
         for 2023–present sessions (100% free, no sign-in required, full 6-channel
         telemetry, 3D track coordinates, stints, pit stops, weather & race control).
      3. Jolpica-F1 API (`https://api.jolpi.ca/ergast/f1`) + MultiViewer for 2018–2022
         historical sessions (100% free, no sign-in required).
      4. Direct FastF1 live-timing download (when optional F1 credentials are configured).
    """
    def has_laps(s) -> bool:
        try:
            return hasattr(s, "laps") and s.laps is not None and not s.laps.empty
        except Exception:
            return False

    load_plan = (
        [(True, True, True), (True, True, False), (False, True, False), (False, False, False)]
        if load_telemetry
        else [(False, True, True), (False, True, False), (False, False, False)]
    )

    # Tier 1: Local pre-cached FastF1 session (.ff1pkl) in either cache directory
    cached_root = _find_cached_fastf1_dir(year, gp, session_type)
    if cached_root is not None:
        try:
            fastf1.Cache.enable_cache(cached_root)
            sess = fastf1.get_session(year, gp, session_type)
            for tel_flag, weath_flag, msg_flag in load_plan:
                try:
                    sess.load(telemetry=tel_flag, laps=True, weather=weath_flag, messages=msg_flag)
                    if has_laps(sess):
                        sess._pitwall_telemetry_loaded = bool(tel_flag)
                        sess._pitwall_cache_root = cached_root
                        _PATCH_STATUS["last_data_source"] = f"Local FastF1 Cache ({os.path.basename(cached_root)})"
                        fastf1.Cache.enable_cache(CACHE_DIR)
                        return sess
                except Exception:
                    continue
        except Exception:
            pass
        finally:
            fastf1.Cache.enable_cache(CACHE_DIR)

    # Resolve schedule event row once for OpenF1 / Jolpica matching
    event_row = None
    try:
        sched = load_schedule(year)
        m = sched[sched["EventName"] == gp]
        if not m.empty:
            event_row = m.iloc[0]
    except Exception:
        event_row = None

    # Tier 2: OpenF1 + MultiViewer + Jolpica-F1 (Free, No Sign-In — 2023 to present)
    if int(year) >= 2023:
        try:
            free_sess = _load_openf1_session(year, gp, session_type, event_row=event_row, load_extras=True)
            if has_laps(free_sess):
                free_sess._pitwall_telemetry_loaded = True
                return free_sess
        except Exception as exc:
            logging.warning(f"OpenF1 session load fallback error: {exc}")

    # Tier 3: Jolpica-F1 + MultiViewer (Free, No Sign-In — 2018 to present historical fallback)
    try:
        jolpica_sess = _load_jolpica_session(year, gp, session_type, event_row=event_row)
        if has_laps(jolpica_sess):
            jolpica_sess._pitwall_telemetry_loaded = True
            return jolpica_sess
    except Exception as exc:
        logging.warning(f"Jolpica session load fallback error: {exc}")

    # Tier 4: Direct FastF1 live-timing fetch (if user has optional F1 credentials configured)
    if f1_credentials_configured():
        try:
            sess = fastf1.get_session(year, gp, session_type)
            for tel_flag, weath_flag, msg_flag in load_plan:
                try:
                    sess.load(telemetry=tel_flag, laps=True, weather=weath_flag, messages=msg_flag)
                    if has_laps(sess):
                        sess._pitwall_telemetry_loaded = bool(tel_flag)
                        sess._pitwall_cache_root = CACHE_DIR
                        _PATCH_STATUS["last_data_source"] = "FastF1 LiveTiming (Authenticated)"
                        return sess
                except Exception:
                    continue
        except Exception:
            pass

    raise ValueError("No lap timing data is available for this session yet.")


def ensure_session_telemetry(sess) -> bool:
    """Lazily load car and position telemetry onto a laps-first FastF1 Session if not already loaded (#203)."""
    if sess is None or isinstance(sess, FreeF1Session):
        return True
    if getattr(sess, "_pitwall_telemetry_loaded", False):
        return True
    with _TELEMETRY_LOCK:
        if getattr(sess, "_pitwall_telemetry_loaded", False):
            return True
        cache_root = getattr(sess, "_pitwall_cache_root", None) or CACHE_DIR
        try:
            fastf1.Cache.enable_cache(cache_root)
            sess.load(telemetry=True, laps=True, weather=True, messages=True)
            sess._pitwall_telemetry_loaded = True
            return True
        except Exception as exc:
            logging.warning(f"Lazy telemetry load failed: {exc}")
            return False
        finally:
            fastf1.Cache.enable_cache(CACHE_DIR)


# ── Live Timing SignalR Recorder Management ───────────────────────────────────
_LIVE_RECORDERS = {}
_LIVE_THREADS = {}


def start_live_recorder(filename: str = "live_timing.txt", timeout: int = 60) -> dict:
    """Start a background SignalRClient recording thread saving live WebSocket timing stream data."""
    try:
        from fastf1.livetiming.client import SignalRClient
        
        filepath = os.path.join(CACHE_DIR, filename) if not os.path.isabs(filename) else filename
        
        if filepath in _LIVE_THREADS and _LIVE_THREADS[filepath].is_alive():
            return {"success": True, "message": "Live SignalR recorder is already running.", "filepath": filepath}
            
        client = SignalRClient(filepath, timeout=timeout)
        _LIVE_RECORDERS[filepath] = client
        
        def _run_recorder():
            try:
                client.start()
            except Exception as exc:
                logging.error(f"Live SignalR recorder error: {exc}")
                
        thread = threading.Thread(target=_run_recorder, daemon=True)
        _LIVE_THREADS[filepath] = thread
        thread.start()
        
        return {"success": True, "message": "Live SignalR recorder started successfully.", "filepath": filepath}
    except Exception as e:
        return {"success": False, "message": f"Failed to start live recorder: {e}", "filepath": filename}


def stop_live_recorder(filename: str = "live_timing.txt") -> dict:
    """Stop live recorder instance if running."""
    filepath = os.path.join(CACHE_DIR, filename) if not os.path.isabs(filename) else filename
    if filepath in _LIVE_THREADS:
        _LIVE_RECORDERS.pop(filepath, None)
        _LIVE_THREADS.pop(filepath, None)
        return {"success": True, "message": "Live recorder stopped successfully."}
    return {"success": False, "message": "No active live recorder found for specified file."}


def get_live_recorder_status(filename: str = "live_timing.txt") -> dict:
    """Return dictionary containing active state, file existence, size, line count, and timestamp."""
    filepath = os.path.join(CACHE_DIR, filename) if not os.path.isabs(filename) else filename
    is_active = filepath in _LIVE_THREADS and _LIVE_THREADS[filepath].is_alive()
    
    if not os.path.exists(filepath):
        return {
            "active": is_active,
            "exists": False,
            "filepath": filepath,
            "size_bytes": 0,
            "line_count": 0,
            "last_modified": "N/A"
        }
        
    try:
        size = os.path.getsize(filepath)
        mtime = datetime.fromtimestamp(os.path.getmtime(filepath)).strftime("%Y-%m-%d %H:%M:%S")
        with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
            lines = sum(1 for _ in f)
        return {
            "active": is_active,
            "exists": True,
            "filepath": filepath,
            "size_bytes": size,
            "line_count": lines,
            "last_modified": mtime
        }
    except Exception:
        return {
            "active": is_active,
            "exists": True,
            "filepath": filepath,
            "size_bytes": 0,
            "line_count": 0,
            "last_modified": "Error reading file"
        }


def load_live_session(year: int, gp: str, session_type: str, live_filename: str = "live_timing.txt"):
    """Load a session using live stream data parsed via LiveTimingData(live_filename)."""
    try:
        from fastf1.livetiming.data import LiveTimingData
        
        filepath = os.path.join(CACHE_DIR, live_filename) if not os.path.isabs(live_filename) else live_filename
        
        if not os.path.exists(filepath) or os.path.getsize(filepath) == 0:
            return None, f"Live timing data file '{live_filename}' is empty or does not exist."
            
        livedata = LiveTimingData(filepath)
        sess = fastf1.get_session(year, gp, session_type)
        sess.load(livedata=livedata)
        return sess, None
    except Exception as e:
        return None, f"Failed to load live session data: {e}"


def livetiming_rejects_requests() -> bool:
    """True only if both F1's livetiming server AND the free OpenF1/Jolpica APIs reject requests.

    Used to decide whether to show the "F1 data server is rejecting requests"
    error. If the free APIs answer, sessions can still load, so no error.
    """
    # Check if OpenF1 or Jolpica-F1 free APIs are reachable first
    try:
        probe = _free_api_get_json(f"{_OPENF1_BASE}/sessions?year=2024", timeout=8)
        if isinstance(probe, list) and len(probe) > 0:
            return False
    except Exception:
        pass

    # Send the stored F1TV token if the user signed in. Without it this probe
    # always got 401 and wrongly reported the server as rejecting everyone.
    headers = {}
    try:
        from fastf1.internals.f1account import token_manager
        token = token_manager.get_stored()
        if token is not None and token.is_valid():
            headers["Authorization"] = token.authorization_header
    except Exception:
        pass
    try:
        resp = curl_requests.get(
            "https://livetiming.formula1.com/static/2024/Index.json",
            headers=headers, impersonate="chrome124", timeout=10,
        )
        return resp.status_code in (401, 403)  # 401/403 = rejected; anything else = reachable
    except Exception:
        return False  # network error: not proof of rejection, don't show the error


def clear_session_cache(year: int, gp: str):
    """Clear incomplete local FastF1 cache directories and Streamlit cache resource for a GP."""
    try:
        import shutil
        gp_clean = str(gp).replace(" ", "_")
        gp_dir_pattern = os.path.join(CACHE_DIR, str(year), f"*{gp_clean}*")
        for gp_dir in glob.glob(gp_dir_pattern):
            # Only remove subdirectories that do NOT contain a complete _extended_timing_data.ff1pkl
            has_complete = glob.glob(os.path.join(gp_dir, "*", "_extended_timing_data.ff1pkl"))
            if not has_complete:
                shutil.rmtree(gp_dir, ignore_errors=True)
    except Exception:
        pass
    try:
        load_session.clear()
    except Exception:
        pass


def format_laptime(td) -> str:
    """Format a `pd.Timedelta` lap or sector duration as `'M:SS.mmm'`, returning `'N/A'` when missing."""
    try:
        if pd.isna(td):
            return "N/A"
        total = td.total_seconds()
        return f"{int(total // 60)}:{total % 60:06.3f}"
    except Exception:
        return "N/A"


def driver_colour(sess, driver: str) -> str:
    """Look up `driver`'s constructor in `sess` and return its team livery hex colour."""
    try:
        return _team_colour(sess.get_driver(driver).get("TeamName", ""))
    except Exception:
        return "#FF8700"


def _build_driver_labels(session) -> dict:
    """
    Build a mapping of driver number → display label, e.g. '4' → 'NOR · Norris'.
    Uses FastF1 driver info for the actual season; falls back to the raw number.
    """
    labels = {}
    try:
        for drv in session.laps["Driver"].dropna().unique():
            try:
                info    = session.get_driver(str(drv))
                abbr    = info.get("Abbreviation", str(drv))
                last    = info.get("LastName", "").strip()
                labels[str(drv)] = f"{abbr} · {last}" if last else abbr
            except Exception:
                labels[str(drv)] = str(drv)
    except Exception:
        pass
    return labels


def get_telemetry_cached(driver: str, lap, sess_key: str):
    """
    Fetch and memoise distance-indexed car telemetry for `(sess_key, driver, lap)` in `st.session_state`.

    Uses `st.session_state` rather than `@st.cache_data` because `lap` and FastF1/FreeF1
    ~3,000-row `Telemetry` DataFrame subclasses are unhashable by Streamlit's cache hasher.
    Callers in single-session Compare Mode pass `sess_key2 or sess_key` (#209) so `sess_key`
    is never `None` when Driver 2 shares the primary session.
    """
    if lap is None:
        return None
    try:
        lap_num = int(lap["LapNumber"])
    except Exception:
        lap_num = -1
    key = f"tel_{sess_key}_{driver}_{lap_num}"
    if key not in st.session_state:
        try:
            # Compute cumulative lap distance (m) once and reuse across waveform, delta, and export panels
            st.session_state[key] = lap.get_car_data().add_distance()
        except Exception as exc:
            st.warning(f"⚠️ No telemetry for {driver}: {exc}")
            st.session_state[key] = None
    return st.session_state[key]


def _format_classification_time(row, is_first=False) -> str:
    """Format final classification time / status for display."""
    try:
        t = row.get("Time")
        status = row.get("Status")
        if pd.isna(t) or status not in ("Finished",):
            return str(status) if pd.notna(status) else "—"
        
        total_seconds = t.total_seconds()
        if is_first:
            hours = int(total_seconds // 3600)
            minutes = int((total_seconds % 3600) // 60)
            seconds = total_seconds % 60
            if hours > 0:
                return f"{hours}:{minutes:02d}:{seconds:06.3f}"
            else:
                return f"{minutes}:{seconds:06.3f}"
        else:
            hours = int(total_seconds // 3600)
            minutes = int((total_seconds % 3600) // 60)
            seconds = total_seconds % 60
            if hours > 0:
                return f"+{hours}:{minutes:02d}:{seconds:06.3f}"
            elif minutes > 0:
                return f"+{minutes}:{seconds:06.3f}s"
            else:
                return f"+{seconds:.3f}s"
    except Exception:
        return "—"


def _map_driver_id_to_number(session, driver_id: str, all_drivers: list) -> str:
    """Map a driver ID (number or abbreviation) to the key used in all_drivers."""
    if not driver_id or not all_drivers:
        return ""
    
    driver_id = str(driver_id).strip().upper()
    if driver_id in all_drivers:
        return driver_id
        
    for key in all_drivers:
        try:
            info = session.get_driver(key)
            abbr = str(info.get("Abbreviation", "")).strip().upper()
            dnum = str(info.get("DriverNumber", "")).strip().upper()
            lname = str(info.get("LastName", "")).strip().upper()
            
            if driver_id in (abbr, dnum) or (lname and driver_id == lname):
                return key
        except Exception:
            pass
            
    return all_drivers[0] if all_drivers else ""


def _get_session_winner(session, all_drivers: list) -> str:
    """Return the driver number/abbreviation string of the session winner / fastest driver."""
    try:
        results = session.results
        if results is not None and not results.empty:
            if "Position" in results.columns and results["Position"].notna().any():
                p1_row = results[results["Position"] == 1]
                if not p1_row.empty:
                    for col in ["Abbreviation", "DriverNumber", "Driver"]:
                        if col in p1_row.columns:
                            val = str(p1_row.iloc[0][col]).strip()
                            if val in all_drivers:
                                return val
                    if "Abbreviation" in p1_row.columns:
                        abbr = str(p1_row.iloc[0]["Abbreviation"]).strip()
                        mapped = _map_driver_id_to_number(session, abbr, all_drivers)
                        if mapped in all_drivers:
                            return mapped
                    if "DriverNumber" in p1_row.columns:
                        dnum = str(p1_row.iloc[0]["DriverNumber"]).strip()
                        mapped = _map_driver_id_to_number(session, dnum, all_drivers)
                        if mapped in all_drivers:
                            return mapped
                            
        if hasattr(session, "laps") and session.laps is not None and not session.laps.empty:
            fastest_lap = session.laps.pick_fastest()
            if fastest_lap is not None and not pd.isna(fastest_lap.get("Driver")):
                val = str(fastest_lap["Driver"]).strip()
                if val in all_drivers:
                    return val
                mapped = _map_driver_id_to_number(session, val, all_drivers)
                if mapped in all_drivers:
                    return mapped
    except Exception:
        pass
    return "NOR" if "NOR" in all_drivers else (all_drivers[0] if all_drivers else "")


def _get_default_gp_index(schedule, event_names: list) -> int:
    """Determine the default Grand Prix index based on the most recent completed event (Issue #53)."""
    try:
        now = pd.Timestamp.now()
        if not schedule.empty and "EventDate" in schedule.columns:
            s_dates = pd.to_datetime(schedule["EventDate"])
            if s_dates.dt.tz is not None:
                s_dates = s_dates.dt.tz_localize(None)
            if now.tz is not None:
                now = now.tz_localize(None)
            past_events = schedule[s_dates <= now]
            if not past_events.empty:
                last_completed_gp = past_events.iloc[-1]["EventName"]
                if last_completed_gp in event_names:
                    return event_names.index(last_completed_gp)
    except Exception:
        pass
        
    if not schedule.empty:
        first_race = schedule.iloc[0]["EventName"]
        if first_race in event_names:
            return event_names.index(first_race)
            
    return 0


def get_constructor_colour(name: str) -> str:
    """
    Resolve a FastF1, OpenF1, or Jolpica/Ergast constructor name to a hex colour.

    Runs a 3-pass lookup (exact key -> bidirectional substring -> suffix-stripped match)
    before falling back to neutral silver-grey (`#B6BABD`).
    """
    # Pass 1: exact match against canonical TEAM_COLOURS keys
    if name in TEAM_COLOURS:
        return TEAM_COLOURS[name]
    # Pass 2: case-insensitive substring match in either direction
    for k, v in TEAM_COLOURS.items():
        if k.lower() in name.lower() or name.lower() in k.lower():
            return v
    # Pass 3: strip common corporate suffixes ("F1 Team", "Racing") and compare stems
    clean_name = name.replace("F1 Team", "").replace("Racing", "").strip()
    for k, v in TEAM_COLOURS.items():
        clean_k = k.replace("F1 Team", "").replace("Racing", "").strip()
        if clean_k.lower() == clean_name.lower():
            return v
    return "#B6BABD"  # Default gray


def is_same_team(team_a: str, team_b: str) -> bool:
    """Return True if two constructor strings refer to the same team across FastF1 and Jolpica/Ergast naming."""
    if not team_a or not team_b:
        return False
    clean_a = team_a.replace("F1 Team", "").replace("Racing", "").strip().lower()
    clean_b = team_b.replace("F1 Team", "").replace("Racing", "").strip().lower()
    return clean_a in clean_b or clean_b in clean_a


def _build_constructor_standings(year: int, round_no: int = None):
    """Fetch Constructor Standings from the Jolpi Ergast API."""
    import requests
    try:
        if round_no is not None and round_no > 0:
            url = f"https://api.jolpi.ca/ergast/f1/{year}/{round_no}/constructorStandings.json"
        else:
            url = f"https://api.jolpi.ca/ergast/f1/{year}/constructorStandings.json"
        resp = requests.get(url, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            lists = data.get("MRData", {}).get("StandingsTable", {}).get("StandingsLists", [])
            if lists:
                return lists[0].get("ConstructorStandings", [])
    except Exception:
        pass
    return None


def get_driver_standings_points(standings_list, drv_abbr: str, drv_num: str, drv_lastname: str) -> str:
    """
    Look up a driver's championship points string in a Jolpica/Ergast `DriverStandings` list.

    Checks 3-letter `code`, `permanentNumber`, and `familyName` in order so mid-season
    stand-ins or differing car numbers still match cleanly; returns `'—'` when absent.
    """
    if not standings_list:
        return "—"
    
    # Try match by code, permanentNumber, or last name (case-insensitive)
    for item in standings_list:
        points = item.get("points", "0")
        driver_info = item.get("Driver", {})
        code = driver_info.get("code", "").upper()
        perm_num = driver_info.get("permanentNumber", "")
        family_name = driver_info.get("familyName", "")
        
        # Check abbreviation match
        if drv_abbr and code and drv_abbr.upper() == code:
            return points
        # Check number match
        if drv_num and perm_num and str(drv_num) == str(perm_num):
            return points
        # Check family name match
        if drv_lastname and family_name and drv_lastname.lower() in family_name.lower():
            return points
            
    return "—"


def _build_driver_standings(year: int, round_no: int = None):
    """Fetch Driver Standings from the Jolpi Ergast API."""
    import requests
    try:
        if round_no is not None and round_no > 0:
            url = f"https://api.jolpi.ca/ergast/f1/{year}/{round_no}/driverStandings.json"
        else:
            url = f"https://api.jolpi.ca/ergast/f1/{year}/driverStandings.json"
        resp = requests.get(url, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            lists = data.get("MRData", {}).get("StandingsTable", {}).get("StandingsLists", [])
            if lists:
                return lists[0].get("DriverStandings", [])
    except Exception:
        pass
    return None


def _build_final_classification(sess_k: str, _results_df: pd.DataFrame):
    """Process and return classification results from FastF1."""
    try:
        df = _results_df.copy()
        if df.empty:
            return None
        
        # Check if it is practice session
        if "Position" in df.columns and df["Position"].isna().all():
            return "PRACTICE"
        
        # Sort by Position
        if "Position" in df.columns:
            df = df.dropna(subset=["Position"]).sort_values("Position").reset_index(drop=True)
            df["Pos"] = df["Position"].astype(int)
        else:
            # Fallback sort by index/position if column not present
            df["Pos"] = df.index + 1
            
        return df
    except Exception:
        return None


def _make_fmt_driver(drv_labels: dict, fallback: dict | None = None):
    """Return a format_func closure for st.selectbox that shows 'ABR · Last Name'.

    Args:
        drv_labels: Primary labels dict built by _build_driver_labels for the session.
        fallback:   Optional fallback dict (e.g. Session 1 labels when Session 2 is
                    missing a driver). Consulted only when drv_labels has no match.

    Usage in app.py::

        _fmt_driver1 = _make_fmt_driver(_drv_labels1)
        _fmt_driver2 = _make_fmt_driver(_drv_labels2 or _drv_labels1, fallback=_drv_labels1)
    """
    def _fmt(num: str) -> str:
        key = str(num)
        label = drv_labels.get(key)
        if label is not None:
            return label
        if fallback is not None:
            return fallback.get(key, key)
        return key
    return _fmt


def _build_lap_history(driver: str, sess_k: str, laps_df: pd.DataFrame):
    """Return cleaned lap DataFrame for a single driver."""
    try:
        # laps_df is a plain pd.DataFrame (not fastf1.core.Laps), so we
        # filter by the Driver column instead of using .pick_drivers().
        laps = laps_df[laps_df["Driver"] == driver].copy()
        laps = laps.dropna(subset=["LapTime", "LapNumber"])
        laps["LapTimeSec"] = laps["LapTime"].dt.total_seconds()
        # filter out obvious outliers (safety car laps, pit laps > 3× median)
        median_t = laps["LapTimeSec"].median()
        laps = laps[laps["LapTimeSec"] < median_t * 2.5].copy()
        laps = laps.sort_values("LapNumber").reset_index(drop=True)
        return laps
    except Exception:
        return None


def _build_fuel_adjusted(driver: str, sess_k: str, fuel_effect: float,
                         laps_df: pd.DataFrame):
    """
    Return DataFrame with raw LapTimeSec and FuelAdjSec columns.
    Fuel correction: subtract (total_laps - lap_number) * fuel_effect
    → normalises all laps to empty-tank pace (equivalent to a flying Q-lap).
    Filters out in-laps and out-laps for accurate analysis.
    """
    try:
        laps = laps_df[laps_df["Driver"] == driver].copy()
        laps = laps.dropna(subset=["LapTime", "LapNumber"])
        
        # Exclude in-laps and out-laps to focus on flying/pace laps
        if "PitOutTime" in laps.columns:
            laps = laps[laps["PitOutTime"].isna()]
        if "PitInTime" in laps.columns:
            laps = laps[laps["PitInTime"].isna()]
            
        if laps.empty:
            return None
            
        laps["LapTimeSec"] = laps["LapTime"].dt.total_seconds()

        # Outlier filter — same as lap history (>2.5× median removed)
        median_t = laps["LapTimeSec"].median()
        laps = laps[laps["LapTimeSec"] < median_t * 2.5].copy()
        laps = laps.sort_values("LapNumber").reset_index(drop=True)

        # Total laps in the session (used to compute remaining fuel)
        total_laps = int(laps_df["LapNumber"].max())

        # Remaining fuel = laps left to run AFTER current lap
        laps["FuelLapsRemaining"] = (total_laps - laps["LapNumber"]).clip(lower=0)
        laps["FuelCorrection"]    = laps["FuelLapsRemaining"] * fuel_effect
        laps["FuelAdjSec"]        = laps["LapTimeSec"] - laps["FuelCorrection"]

        return laps[["LapNumber", "LapTimeSec", "FuelAdjSec",
                     "FuelCorrection", "Compound"]].copy()
    except Exception:
        return None


def _build_fuel_sim_leaderboard(sess_k: str, fuel_effect: float, laps_df: pd.DataFrame):
    """
    Simulate qualifying order by calculating the median fuel-adjusted pace
    for each driver in the session. Filters out in-laps and out-laps.
    """
    try:
        results = []
        all_drvs = laps_df["Driver"].unique()
        total_laps = int(laps_df["LapNumber"].max())
        
        for drv in all_drvs:
            drv_laps = laps_df[laps_df["Driver"] == drv].copy()
            drv_laps = drv_laps.dropna(subset=["LapTime", "LapNumber"])
            if drv_laps.empty:
                continue
                
            # Exclude in-laps and out-laps to get true representative pace
            if "PitOutTime" in drv_laps.columns:
                drv_laps = drv_laps[drv_laps["PitOutTime"].isna()]
            if "PitInTime" in drv_laps.columns:
                drv_laps = drv_laps[drv_laps["PitInTime"].isna()]
                
            if drv_laps.empty:
                continue
                
            drv_laps["LapTimeSec"] = drv_laps["LapTime"].dt.total_seconds()
            
            # Outlier filter
            median_t = drv_laps["LapTimeSec"].median()
            drv_laps = drv_laps[drv_laps["LapTimeSec"] < median_t * 2.5].copy()
            if drv_laps.empty:
                continue
                
            drv_laps = drv_laps.sort_values("LapNumber").reset_index(drop=True)
            drv_laps["FuelLapsRemaining"] = (total_laps - drv_laps["LapNumber"]).clip(lower=0)
            drv_laps["FuelCorrection"]    = drv_laps["FuelLapsRemaining"] * fuel_effect
            drv_laps["FuelAdjSec"]        = drv_laps["LapTimeSec"] - drv_laps["FuelCorrection"]
            
            median_adj = drv_laps["FuelAdjSec"].median()
            best_adj   = drv_laps["FuelAdjSec"].min()
            laps_count = len(drv_laps)
            
            # Extract tyre compound used on the best fuel-adjusted lap
            best_idx = drv_laps["FuelAdjSec"].idxmin()
            best_compound = str(drv_laps.loc[best_idx, "Compound"]).upper() if "Compound" in drv_laps.columns else "UNKNOWN"
            if best_compound in ("NAN", "NONE", ""):
                best_compound = "UNKNOWN"
            
            results.append({
                "Driver": drv,
                "MedianAdjSec": median_adj,
                "BestAdjSec": best_adj,
                "BestCompound": best_compound,
                "Laps": laps_count
            })
            
        if not results:
            return None
            
        df = pd.DataFrame(results)
        df = df.sort_values("MedianAdjSec").reset_index(drop=True)
        df["Pos"] = df.index + 1
        
        p1_median = df.loc[0, "MedianAdjSec"]
        df["GapToLeader"] = df["MedianAdjSec"] - p1_median
        
        return df
    except Exception:
        return None


def _build_stints(driver: str, sess_k: str, laps_df: pd.DataFrame):
    """Return a list of stint dicts: {compound, start_lap, end_lap, laps, fresh}."""
    try:
        laps = laps_df[laps_df["Driver"] == driver].copy()
        laps = laps.dropna(subset=["LapNumber"]).sort_values("LapNumber")
        stints, current = [], None
        for _, row in laps.iterrows():
            cmp = str(row.get("Compound", "UNKNOWN")).upper()
            if cmp in ("NAN", "NONE", ""):
                cmp = "UNKNOWN"
            ln = int(row["LapNumber"])
            fresh = bool(row.get("FreshTyre", False))
            if current is None or cmp != current["compound"] or (
                "PitOutTime" in row and pd.notna(row.get("PitOutTime"))
            ):
                if current:
                    stints.append(current)
                current = {"compound": cmp, "start_lap": ln,
                           "end_lap": ln, "fresh": fresh}
            else:
                current["end_lap"] = ln
        if current:
            stints.append(current)
        for s in stints:
            s["laps"] = s["end_lap"] - s["start_lap"] + 1
        return stints
    except Exception:
        return []


def _build_pit_stops(driver: str, sess_k: str, laps_df: pd.DataFrame) -> list[dict] | None:
    """Return a list of pit stop dicts for one driver: lap, duration_s, old_cmp, new_cmp.

    Supports both single-row (PitInTime and PitOutTime on same lap) and standard
    two-row (PitInTime on in-lap i, PitOutTime on out-lap i+1) timing structures.
    """
    try:
        laps = laps_df[laps_df["Driver"] == driver].copy()
        laps = laps.sort_values("LapNumber").reset_index(drop=True)

        stops = []
        for i, row in laps.iterrows():
            pit_in = row.get("PitInTime")
            if pd.isna(pit_in):
                continue

            pit_out = row.get("PitOutTime")
            if pd.isna(pit_out) and i + 1 < len(laps):
                pit_out = laps.iloc[i + 1].get("PitOutTime")

            if pd.isna(pit_out):
                continue

            try:
                duration_s = (pit_out - pit_in).total_seconds()
                if duration_s < 0 or duration_s > 600:
                    duration_s = None
            except Exception:
                duration_s = None

            # Compound before pit = this lap's compound
            old_cmp = str(row.get("Compound", "?")).title()

            # Compound after pit = next lap's compound
            new_cmp = "?"
            if i + 1 < len(laps):
                next_cmp = laps.iloc[i + 1].get("Compound", "?")
                if pd.notna(next_cmp):
                    new_cmp = str(next_cmp).title()

            stops.append({
                "lap":      int(row["LapNumber"]),
                "duration": round(duration_s, 1) if duration_s is not None else None,
                "old_cmp":  old_cmp,
                "new_cmp":  new_cmp,
            })
        return stops if stops else None
    except Exception:
        return None


def _build_fuel_decoupled_tyre_deg(
    driver: str,
    laps_df: pd.DataFrame,
    fuel_effect: float = 0.035,
    total_laps: int | None = None
) -> list[dict] | None:
    """Build per-stint tyre degradation data decoupled from fuel burn-off mass gains.

    As a Formula 1 car burns ~0.3 kg of fuel per lap, it naturally accelerates by
    approximately 0.030–0.040 s/lap. This weight reduction masks the true rate of
    mechanical tyre degradation, creating artificially flat or negative degradation slopes.

    This function decouples fuel burn to compute True Mechanical Tyre Wear:
    - Normalizes lap times to zero-fuel (qualifying weight):
      ``LapTime_s_fuel_corr = LapTime_s_raw - fuel_effect * (TotalLaps - LapNumber)``
    - Computes both raw timing-screen degradation slope (``raw_slope``) and pure
      mechanical tyre wear slope (``fuel_corrected_slope`` / ``true_deg_rate``).
    - Fits degree-2 quadratic polynomial curves on both raw and decoupled pace.
    - Estimates true thermal cliff lap (+1.5 s pace drop relative to fresh tyre base pace).

    Parameters
    ----------
    driver : str
        Three-letter driver code or identifier.
    laps_df : pd.DataFrame
        Session laps DataFrame containing at minimum ``Driver``, ``LapNumber``,
        ``TyreLife``, ``LapTime``, ``Stint``, ``Compound``, ``IsAccurate``, ``TrackStatus``.
    fuel_effect : float, default 0.035
        Pace penalty per lap of fuel (seconds per lap). Default is 0.035 s/lap.
    total_laps : int | None, optional
        Total session laps. If None, inferred from ``laps_df["LapNumber"].max()``.

    Returns
    -------
    list[dict] | None
        List of stint dictionaries containing raw and fuel-decoupled degradation
        metrics, regression models, cliff lap predictions, and individual lap records.
    """
    CLIFF_THRESHOLD_S = 1.5

    try:
        if laps_df is None or laps_df.empty:
            return None

        laps = laps_df[laps_df["Driver"] == driver].copy()
        if laps.empty:
            return None

        # Filter out in-laps, out-laps and safety car periods
        clean_laps = laps[
            (laps["IsAccurate"] == True) &
            (~laps["TrackStatus"].astype(str).str.contains("4|5|6|7")) &
            (laps["LapTime"].notna())
        ].copy()

        if clean_laps.empty:
            return None

        if "LapNumber" not in clean_laps.columns or clean_laps["LapNumber"].dropna().empty:
            clean_laps["LapNumber"] = np.arange(1, len(clean_laps) + 1)

        clean_laps = clean_laps.dropna(subset=["LapNumber", "LapTime"]).copy()
        if clean_laps.empty:
            return None

        clean_laps["LapTime_s_raw"] = clean_laps["LapTime"].dt.total_seconds()

        # Determine total session laps
        if total_laps is None:
            if "LapNumber" in laps_df.columns and not laps_df["LapNumber"].dropna().empty:
                total_laps = int(laps_df["LapNumber"].max())
            else:
                total_laps = int(clean_laps["LapNumber"].max())

        # Compute fuel mass correction: lap time without remaining fuel weight
        fuel_laps_remaining = (total_laps - clean_laps["LapNumber"]).clip(lower=0)
        clean_laps["FuelCorrection_s"] = fuel_laps_remaining * fuel_effect
        clean_laps["LapTime_s_fuel_corr"] = clean_laps["LapTime_s_raw"] - clean_laps["FuelCorrection_s"]

        # Default LapTime_s is fuel-corrected when fuel_effect > 0, else raw
        if fuel_effect > 0:
            clean_laps["LapTime_s"] = clean_laps["LapTime_s_fuel_corr"]
        else:
            clean_laps["LapTime_s"] = clean_laps["LapTime_s_raw"]

        stints_data = []
        for (stint, compound), group in clean_laps.groupby(["Stint", "Compound"]):
            group = group.sort_values("LapNumber")
            # Only consider stints with at least 4 valid laps
            if len(group) < 4:
                continue

            x_vals = np.array(group["TyreLife"].values, dtype=float)
            y_raw = np.array(group["LapTime_s_raw"].values, dtype=float)
            y_corr = np.array(group["LapTime_s_fuel_corr"].values, dtype=float)
            y_active = y_corr if fuel_effect > 0 else y_raw

            # ── Linear regressions ──────────────────────────────────────────
            raw_slope, raw_intercept = np.polyfit(x_vals, y_raw, 1)
            corr_slope, corr_intercept = np.polyfit(x_vals, y_corr, 1)

            active_slope = corr_slope if fuel_effect > 0 else raw_slope
            active_base_pace = corr_intercept if fuel_effect > 0 else raw_intercept

            # ── Quadratic regressions (non-linear thermal degradation) ──────
            quad_coeffs = None
            cliff_lap: int | None = None
            raw_quad_coeffs = None
            raw_cliff_lap: int | None = None

            # 1) Fuel-corrected (or active) quadratic model
            try:
                if len(x_vals) >= 5:
                    a, b, c = np.polyfit(x_vals, y_active, 2)
                    quad_coeffs = (float(a), float(b), float(c))
                    quad_base = np.polyval([a, b, c], x_vals.min())
                    cliff_target = quad_base + CLIFF_THRESHOLD_S

                    discriminant = b**2 - 4 * a * (c - cliff_target)
                    if a > 1e-9 and discriminant >= 0:
                        x_cliff = (-b + np.sqrt(discriminant)) / (2 * a)
                        if x_cliff > x_vals.min():
                            cliff_lap = max(int(round(x_cliff)), int(x_vals.min()) + 1)
            except Exception:
                quad_coeffs = None
                cliff_lap = None

            # Fallback: linear cliff extrapolation for active pace
            if cliff_lap is None and active_slope > 1e-6:
                x_cliff_linear = (active_base_pace + CLIFF_THRESHOLD_S - active_base_pace) / active_slope
                if x_cliff_linear > 0:
                    cliff_lap = max(int(round(x_vals.min() + x_cliff_linear)), int(x_vals.min()) + 1)

            # 2) Raw uncorrected quadratic model (for baseline comparison)
            try:
                if len(x_vals) >= 5:
                    ra, rb, rc = np.polyfit(x_vals, y_raw, 2)
                    raw_quad_coeffs = (float(ra), float(rb), float(rc))
                    r_quad_base = np.polyval([ra, rb, rc], x_vals.min())
                    r_cliff_target = r_quad_base + CLIFF_THRESHOLD_S

                    r_discriminant = rb**2 - 4 * ra * (rc - r_cliff_target)
                    if ra > 1e-9 and r_discriminant >= 0:
                        r_x_cliff = (-rb + np.sqrt(r_discriminant)) / (2 * ra)
                        if r_x_cliff > x_vals.min():
                            raw_cliff_lap = max(int(round(r_x_cliff)), int(x_vals.min()) + 1)
            except Exception:
                raw_quad_coeffs = None
                raw_cliff_lap = None

            if raw_cliff_lap is None and raw_slope > 1e-6:
                r_x_cliff_linear = (raw_intercept + CLIFF_THRESHOLD_S - raw_intercept) / raw_slope
                if r_x_cliff_linear > 0:
                    raw_cliff_lap = max(int(round(x_vals.min() + r_x_cliff_linear)), int(x_vals.min()) + 1)

            # ── Remaining laps and pit window ────────────────────────────────
            last_tyre_life = int(x_vals.max())
            remaining_laps = max(cliff_lap - last_tyre_life, 0) if cliff_lap is not None else None
            pit_window_low = max(cliff_lap - 3, 1) if cliff_lap is not None else None
            pit_window_high = cliff_lap + 3 if cliff_lap is not None else None

            stints_data.append({
                "stint": int(stint),
                "compound": str(compound),
                "laps": group[[
                    "TyreLife", "LapTime_s", "LapTime_s_raw", "LapTime_s_fuel_corr", "FuelCorrection_s", "LapNumber"
                ]].to_dict(orient="records"),
                # Predictive crossover fields
                "slope": float(active_slope),
                "base_pace": float(active_base_pace),
                "raw_slope": float(raw_slope),
                "raw_base_pace": float(raw_intercept),
                "fuel_corrected_slope": float(corr_slope),
                "fuel_corrected_base_pace": float(corr_intercept),
                "true_deg_rate": float(corr_slope),
                "fuel_effect": float(fuel_effect),
                "quad_coeffs": quad_coeffs,
                "raw_quad_coeffs": raw_quad_coeffs,
                "last_tyre_life": last_tyre_life,
                "cliff_lap": cliff_lap,
                "raw_cliff_lap": raw_cliff_lap,
                "remaining_laps": remaining_laps,
                "pit_window_low": pit_window_low,
                "pit_window_high": pit_window_high,
                "cliff_threshold_s": CLIFF_THRESHOLD_S,
                "is_fuel_decoupled": bool(fuel_effect > 0),
            })
        return stints_data if stints_data else None
    except Exception:
        return None


def _build_tyre_deg_data(
    driver: str,
    laps_df: pd.DataFrame,
    fuel_effect: float = 0.0
) -> list[dict] | None:
    """Build per-stint tyre degradation data with predictive cliff lap estimation.

    Maintains full backward compatibility for callers and automated test suites.
    When ``fuel_effect > 0``, delegates to :func:`_build_fuel_decoupled_tyre_deg`.
    """
    return _build_fuel_decoupled_tyre_deg(
        driver=driver,
        laps_df=laps_df,
        fuel_effect=fuel_effect
    )


def _build_consistency_analysis(sess_k: str, laps_df: pd.DataFrame, drivers: list[str] = None) -> dict | None:
    """
    Calculate driver lap time variance per stint, overall consistency index,
    and clean air vs traffic deficit.
    """
    try:
        if laps_df is None or laps_df.empty:
            return None

        df = laps_df.copy()
        if "LapTime" not in df.columns or "Driver" not in df.columns:
            return None

        df = df.dropna(subset=["LapTime", "Driver"]).copy()
        if df.empty:
            return None

        df["LapTime_s"] = df["LapTime"].dt.total_seconds()

        # Clean laps mask: filter out in-laps, out-laps, and safety car / red flag periods
        clean_mask = (df["LapTime_s"] > 0)
        if "IsAccurate" in df.columns:
            clean_mask = clean_mask & (df["IsAccurate"] == True)
        if "PitInTime" in df.columns:
            clean_mask = clean_mask & (df["PitInTime"].isna())
        if "PitOutTime" in df.columns:
            clean_mask = clean_mask & (df["PitOutTime"].isna())
        if "TrackStatus" in df.columns:
            clean_mask = clean_mask & (~df["TrackStatus"].astype(str).str.contains("4|5|6|7"))

        clean_df_all = df[clean_mask].copy()
        if clean_df_all.empty:
            return None

        if drivers:
            clean_df_all = clean_df_all[clean_df_all["Driver"].isin(drivers)].copy()
            if clean_df_all.empty:
                return None

        clean_df_all["IsTraffic"] = False

        # Categorize Clean Air vs Traffic via position gap if available
        try:
            if "Position" in clean_df_all.columns and "LapNumber" in clean_df_all.columns:
                pos_per_lap = clean_df_all.groupby(["LapNumber", "Driver"])["Position"].first().unstack(level=1)
                traffic_flags = {}
                for lap, lap_positions in pos_per_lap.iterrows():
                    sorted_pos = lap_positions.dropna().sort_values()
                    prev_drv = None
                    for drv, pos in sorted_pos.items():
                        if pos == 1 or prev_drv is None:
                            traffic_flags[(drv, lap)] = False
                        else:
                            drv_laps = clean_df_all[(clean_df_all["Driver"] == drv) & (clean_df_all["LapNumber"] <= lap)]["LapTime_s"].sum()
                            prev_laps = clean_df_all[(clean_df_all["Driver"] == prev_drv) & (clean_df_all["LapNumber"] <= lap)]["LapTime_s"].sum()
                            gap = drv_laps - prev_laps
                            traffic_flags[(drv, lap)] = (0.0 <= gap <= 1.5)
                        prev_drv = drv
                clean_df_all["IsTraffic"] = clean_df_all.apply(
                    lambda r: traffic_flags.get((r["Driver"], r["LapNumber"]), False), axis=1
                )
        except Exception:
            pass

        result_drivers = {}
        processed_clean_laps = []

        for drv, drv_df in clean_df_all.groupby("Driver"):
            drv_laps = drv_df.sort_values("LapNumber").copy()
            if drv_laps.empty:
                continue

            median_t = drv_laps["LapTime_s"].median()
            valid_laps = drv_laps[drv_laps["LapTime_s"] <= median_t * 1.20].copy()
            if valid_laps.empty:
                valid_laps = drv_laps.copy()

            processed_clean_laps.append(valid_laps)

            overall_std = float(valid_laps["LapTime_s"].std()) if len(valid_laps) > 1 else 0.0
            overall_score = round(max(0.0, min(100.0, 100.0 - overall_std * 30.0)), 1)

            clean_air_laps = valid_laps[~valid_laps["IsTraffic"]]
            traffic_laps = valid_laps[valid_laps["IsTraffic"]]

            if clean_air_laps.empty and traffic_laps.empty:
                clean_air_laps = valid_laps[valid_laps["LapTime_s"] <= median_t * 1.02]
                traffic_laps = valid_laps[valid_laps["LapTime_s"] > median_t * 1.02]

            clean_air_pace = float(clean_air_laps["LapTime_s"].median()) if not clean_air_laps.empty else median_t
            traffic_pace = float(traffic_laps["LapTime_s"].median()) if not traffic_laps.empty else clean_air_pace
            traffic_deficit = round(max(0.0, traffic_pace - clean_air_pace), 3)

            stints_list = []
            stint_col = "Stint" if "Stint" in valid_laps.columns else None

            if stint_col:
                for stint_num, s_group in valid_laps.groupby(stint_col):
                    cmp = str(s_group["Compound"].iloc[0]).upper() if "Compound" in s_group.columns else "UNKNOWN"
                    s_std = float(s_group["LapTime_s"].std()) if len(s_group) > 1 else 0.0
                    s_score = round(max(0.0, min(100.0, 100.0 - s_std * 30.0)), 1)
                    s_median = float(s_group["LapTime_s"].median())
                    stints_list.append({
                        "stint": int(stint_num),
                        "compound": cmp,
                        "std": round(s_std, 3),
                        "score": s_score,
                        "median": s_median,
                        "count": len(s_group),
                        "laps_df": s_group
                    })
            else:
                stints_list.append({
                    "stint": 1,
                    "compound": "UNKNOWN",
                    "std": round(overall_std, 3),
                    "score": overall_score,
                    "median": median_t,
                    "count": len(valid_laps),
                    "laps_df": valid_laps
                })

            result_drivers[drv] = {
                "overall_std": round(overall_std, 3),
                "overall_score": overall_score,
                "clean_air_pace": clean_air_pace,
                "traffic_pace": traffic_pace,
                "traffic_deficit": traffic_deficit,
                "clean_laps_count": len(valid_laps),
                "stints": stints_list,
                "clean_df": valid_laps
            }

        combined_clean_df = pd.concat(processed_clean_laps, ignore_index=True) if processed_clean_laps else None

        return {
            "drivers": result_drivers,
            "all_clean_laps": combined_clean_df
        }
    except Exception:
        return None


def _build_weather_correlation_data(sess_k: str, laps_df: pd.DataFrame, _session_obj=None, drivers: list[str] = None) -> dict | None:
    """
    Correlate track/air temperature changes and rainfall intensity with lap time
    drop-offs and tyre compound performance.
    """
    try:
        if laps_df is None or laps_df.empty:
            return None

        laps = laps_df.copy()
        if "LapTime" not in laps.columns or "Driver" not in laps.columns or "LapNumber" not in laps.columns:
            return None

        laps = laps.dropna(subset=["LapTime", "Driver", "LapNumber"]).copy()
        if laps.empty:
            return None

        laps["LapTime_s"] = laps["LapTime"].dt.total_seconds()
        laps["LapNumber"] = laps["LapNumber"].astype(int)

        clean_mask = (laps["LapTime_s"] > 0)
        if "IsAccurate" in laps.columns:
            clean_mask = clean_mask & (laps["IsAccurate"] == True)
        if "PitInTime" in laps.columns:
            clean_mask = clean_mask & (laps["PitInTime"].isna())
        if "PitOutTime" in laps.columns:
            clean_mask = clean_mask & (laps["PitOutTime"].isna())
        if "TrackStatus" in laps.columns:
            clean_mask = clean_mask & (~laps["TrackStatus"].astype(str).str.contains("4|5|6|7"))

        clean_laps = laps[clean_mask].copy()

        # Extract weather data from _session_obj if available
        weather_df = None
        if _session_obj is not None and hasattr(_session_obj, "weather_data"):
            try:
                w_raw = _session_obj.weather_data
                if w_raw is not None and not w_raw.empty and "Time" in w_raw.columns:
                    weather_df = w_raw.copy()
            except Exception:
                weather_df = None

        # Merge weather onto laps_df by Time using merge_asof if weather_df exists
        if weather_df is not None and "Time" in laps.columns:
            try:
                laps_sorted = laps.sort_values("Time").copy()
                w_sorted = weather_df.sort_values("Time").copy()
                laps = pd.merge_asof(laps_sorted, w_sorted, on="Time", direction="nearest", suffixes=("", "_w")).sort_values(["Driver", "LapNumber"]).copy()
                if not clean_laps.empty and "Time" in clean_laps.columns:
                    clean_laps = pd.merge_asof(clean_laps.sort_values("Time"), w_sorted, on="Time", direction="nearest", suffixes=("", "_w"))
            except Exception:
                pass

        # Build lap-level weather summary
        lap_weather = {}
        if "TrackTemp" in laps.columns:
            for lap_num, grp in laps.groupby("LapNumber"):
                t_trk = float(grp["TrackTemp"].dropna().median()) if not grp["TrackTemp"].dropna().empty else None
                t_air = float(grp["AirTemp"].dropna().median()) if "AirTemp" in grp.columns and not grp["AirTemp"].dropna().empty else None
                rain = bool(grp["Rainfall"].dropna().any()) if "Rainfall" in grp.columns and not grp["Rainfall"].dropna().empty else False
                hum = float(grp["Humidity"].dropna().median()) if "Humidity" in grp.columns and not grp["Humidity"].dropna().empty else None
                med_pace = float(clean_laps[clean_laps["LapNumber"] == lap_num]["LapTime_s"].median()) if not clean_laps[clean_laps["LapNumber"] == lap_num].empty else None
                lap_weather[int(lap_num)] = {
                    "TrackTemp": t_trk,
                    "AirTemp": t_air,
                    "Rainfall": rain,
                    "Humidity": hum,
                    "MedianPace": med_pace
                }

        lap_weather_df = pd.DataFrame.from_dict(lap_weather, orient="index")
        if not lap_weather_df.empty:
            lap_weather_df.index.name = "LapNumber"
            lap_weather_df = lap_weather_df.reset_index().sort_values("LapNumber")

        # Detect Slick vs Wet Rain Crossover Laps
        crossover_laps = []
        wet_compounds = {"INTERMEDIATE", "WET"}
        if "Compound" in laps.columns:
            prev_has_wet = None
            for lap_num, grp in laps.sort_values("LapNumber").groupby("LapNumber"):
                cmps = {str(c).upper() for c in grp["Compound"].dropna()}
                has_wet = bool(cmps.intersection(wet_compounds))
                if prev_has_wet is not None and has_wet != prev_has_wet:
                    crossover_laps.append(int(lap_num))
                prev_has_wet = has_wet

        driver_laps_dict = {}
        target_drivers = drivers if drivers else laps["Driver"].unique().tolist()
        for drv in target_drivers:
            drv_clean = clean_laps[clean_laps["Driver"] == drv].sort_values("LapNumber").copy()
            if not drv_clean.empty:
                driver_laps_dict[drv] = drv_clean

        trk_temps = laps["TrackTemp"].dropna() if "TrackTemp" in laps.columns else pd.Series(dtype=float)
        air_temps = laps["AirTemp"].dropna() if "AirTemp" in laps.columns else pd.Series(dtype=float)
        rain_laps = laps[laps["Rainfall"] == True]["LapNumber"].nunique() if "Rainfall" in laps.columns else 0

        corr_val = None
        if not clean_laps.empty and "TrackTemp" in clean_laps.columns:
            valid_corr_data = clean_laps.dropna(subset=["TrackTemp", "LapTime_s"])
            if len(valid_corr_data) >= 5:
                corr_val = float(valid_corr_data["TrackTemp"].corr(valid_corr_data["LapTime_s"]))

        stats = {
            "track_temp_min": round(float(trk_temps.min()), 1) if not trk_temps.empty else None,
            "track_temp_max": round(float(trk_temps.max()), 1) if not trk_temps.empty else None,
            "track_temp_avg": round(float(trk_temps.mean()), 1) if not trk_temps.empty else None,
            "air_temp_avg": round(float(air_temps.mean()), 1) if not air_temps.empty else None,
            "rainfall_detected": bool(rain_laps > 0),
            "wet_laps_count": int(rain_laps),
            "crossover_laps": crossover_laps,
            "temp_correlation": round(corr_val, 3) if corr_val is not None and not np.isnan(corr_val) else None,
        }

        return {
            "laps_weather_df": lap_weather_df,
            "driver_laps": driver_laps_dict,
            "stats": stats
        }
    except Exception:
        return None


# ── Review notes (#154): Track Evolution & Grip Improvement Ramp Index ────────
# Merged from the former code_review_issue_154.md. Covers _theil_sen_estimate,
# _robust_linear_fit and _build_track_evolution_data, and why they look the way they do.
#
# Defects found by tests / real-data validation (all silent failures, not crashes):
#  1. Trim-band collapse in _robust_linear_fit. Once gross outliers went, the surviving
#     near-linear points had residuals ~0, so MAD collapsed and the next pass rejected
#     almost everything (30 points -> 3). Fix: scale_floor of 1 ms (F1 timing resolution,
#     so the band cannot shrink below measurement precision) plus a min_inlier_frac (0.5)
#     backstop.
#  2. An OLS seed gave a ~2x wrong slope (-0.0405 vs true -0.02): the reference line was
#     tilted by the very outliers being rejected, so the band discarded the clean laps at
#     both ends. Fix: seed with Theil-Sen (median of pairwise slopes, ~29% breakdown point).
#  3. Qualifying knockout bias inflated the ramp ~2-3x. Slow cars stop running after Q1/Q2,
#     so late-session flyers come only from fast cars and the field "improves" with no
#     change in grip. Fix: driver fixed effects - subtract each driver's median flyer and add
#     back the field median (PaceAdjusted_s); single-flyer drivers are plotted but not fitted,
#     and the minimum-sample check (10) counts fittable laps. Real sessions, before -> after:
#       2024 Bahrain Q  -28.5 ms/min, -1.639 s, R2 0.822  ->  -10.0 ms/min, -0.578 s, R2 0.351
#       2024 China Q   -23.9 ms/min, -1.657 s, R2 0.683  ->  -13.2 ms/min, -0.915 s, R2 0.629
#     The lower Bahrain R2 is expected: the old fit was explaining car-to-car pace, not grip.
#     Regression test: test_build_track_evolution_data_removes_qualifying_knockout_bias
#     (-17.7 ms/min against the pre-fix loader, -10 +/- 1 with the fix).
#  4. weather_data access sat OUTSIDE the inner try. FastF1 exposes it as a property that
#     raises when the session was loaded with weather=False; a non-AttributeError escaped to
#     the outer handler and discarded the whole model over a missing temperature trace. Now
#     getattr(..., None) inside the try (test_build_track_evolution_data_survives_broken_weather_object).
#
# Notes and limits:
#  - Gated to Practice / Qualifying by the renderer; Race and Sprint pace is dominated by
#    fuel burn and stint phases, which would swamp the evolution signal.
#  - Minimum sample: 10 fittable flyers (within 107% of the session best, from drivers with
#    2+ flyers); below that the builder returns None and the UI explains why.
#  - Theil-Sen pair enumeration is O(n^2); above 200,000 pairs a deterministic seeded
#    subsample is used so large lap sets stay bounded.
#  - Never validated in the browser for dark/light mode or compare mode (static render only).
def _theil_sen_estimate(
    x: np.ndarray,
    y: np.ndarray,
    max_pairs: int = 200_000,
    seed: int = 0
) -> tuple[float, float]:
    """Theil-Sen robust line estimate: median of pairwise slopes, median intercept.

    Tolerates up to ~29% contaminated points, which comfortably covers the
    traffic and lift-and-coast laps that survive flyer filtering. Pair
    enumeration is O(n^2), so for large lap sets a deterministic random subsample
    of ``max_pairs`` pairs is used instead of the full set.
    """
    n = len(x)
    if n < 2:
        return 0.0, float(np.median(y)) if n else 0.0

    total_pairs = n * (n - 1) // 2
    if total_pairs <= max_pairs:
        i_idx, j_idx = np.triu_indices(n, k=1)
    else:
        rng = np.random.default_rng(seed)
        i_idx = rng.integers(0, n, size=max_pairs)
        j_idx = rng.integers(0, n, size=max_pairs)

    dx = x[j_idx] - x[i_idx]
    valid = dx != 0
    if not np.any(valid):
        return 0.0, float(np.median(y))

    slopes = (y[j_idx][valid] - y[i_idx][valid]) / dx[valid]
    slope = float(np.median(slopes))
    intercept = float(np.median(y - slope * x))
    return slope, intercept


def _robust_linear_fit(
    x: np.ndarray,
    y: np.ndarray,
    max_iter: int = 3,
    sigma: float = 2.0,
    scale_floor: float = 1e-3,
    min_inlier_frac: float = 0.5
) -> tuple[float, float, np.ndarray] | None:
    """Fit y = m*x + c with iterative MAD-based outlier trimming.

    Ordinary least squares is dominated by traffic laps, lift-and-coast runs and
    fuel-heavy race simulations, all of which sit far above the evolving track
    limit. Each iteration refits on the points whose residual lies within
    ``sigma`` robust standard deviations (1.4826 x MAD) of the current line.

    ``scale_floor`` keeps the trim band from collapsing: once the gross outliers
    are gone the residuals of a near-linear field fall to ~0, MAD follows, and an
    unfloored band would then reject almost every remaining point. The default
    1 ms matches F1 lap timing resolution, so the band can never shrink below the
    precision of the underlying measurement. ``min_inlier_frac`` is a second
    backstop that refuses any trim discarding more than half the sample.

    Returns
    -------
    tuple[float, float, np.ndarray] | None
        ``(slope, intercept, inlier_mask)``, or None when fewer than three
        usable points survive.
    """
    if x is None or y is None or len(x) < 3 or len(x) != len(y):
        return None

    mask = np.ones(len(x), dtype=bool)

    # Seed with Theil-Sen (median of pairwise slopes) rather than OLS. An OLS
    # seed is itself dragged by the traffic laps we are trying to reject, and a
    # residual band measured against that tilted line rejects the clean points
    # at both ends of the session instead of the outliers.
    slope, intercept = _theil_sen_estimate(x, y)

    min_keep = max(3, int(np.ceil(min_inlier_frac * len(x))))

    for _ in range(max_iter):
        residuals = y - (slope * x + intercept)
        mad = float(np.median(np.abs(residuals[mask] - np.median(residuals[mask]))))
        robust_std = max(1.4826 * mad, scale_floor)
        new_mask = np.abs(residuals) <= sigma * robust_std
        # Stop on a degenerate or over-aggressive trim, or once the set is stable
        if new_mask.sum() < min_keep or np.array_equal(new_mask, mask):
            break
        mask = new_mask
        slope, intercept = np.polyfit(x[mask], y[mask], 1)

    return float(slope), float(intercept), mask


@st.cache_data(show_spinner=False, ttl=3600)
def _build_track_evolution_data(
    sess_k: str,
    laps_df: pd.DataFrame,
    _session_obj=None,
    reference_percent: float = 1.07
) -> dict | None:
    """Model circuit rubbering-in by fitting the multi-car flyer lap distribution over session time.

    As a Practice or Qualifying session runs, rubber laid into the racing line
    progressively raises grip, so the whole field laps faster independently of
    any single driver's improvement. This function isolates that effect:

    - Keeps only valid flyer laps (accurate, green-flag, no in-lap or out-lap)
      and drops laps slower than ``reference_percent`` of the session best, which
      removes cool-down, traffic and race-simulation running.
    - Removes each driver's own pace level (driver fixed effects) by subtracting
      their median flyer time and re-levelling to the field median. Without this,
      a Qualifying knockout biases the ramp: slower cars stop running after Q1/Q2,
      so the late-session field is faster purely by composition, not grip.
    - Fits a robust linear regression of pace-adjusted lap time against elapsed
      session minutes across all cars with 2+ flyers, giving the Track Evolution
      Ramp Rate in ms per minute.
    - Fits a degree-2 polynomial as the displayed trend curve, since rubbering-in
      typically saturates late in the session.
    - Merges the track temperature profile so grip gain can be read against
      falling or rising surface temperature.

    Parameters
    ----------
    sess_k : str
        Session cache key, present so Streamlit caches per session.
    laps_df : pd.DataFrame
        Session laps DataFrame with at minimum ``Driver``, ``LapNumber``,
        ``LapTime`` and ``Time``.
    _session_obj : optional
        FastF1 session object, read only for ``weather_data``. Underscore-prefixed
        so Streamlit does not attempt to hash it.
    reference_percent : float, default 1.07
        Flyer cutoff as a multiple of the session best lap. 1.07 mirrors the
        107% qualifying rule and reliably separates push laps from everything else.

    Returns
    -------
    dict | None
        ``{"laps": DataFrame, "trend": dict, "temp_profile": DataFrame|None, "stats": dict}``
        or None when the session has too few flyer laps to model.
    """
    MIN_FLYERS = 10

    try:
        if laps_df is None or laps_df.empty:
            return None

        required = {"LapTime", "Driver", "Time"}
        if not required.issubset(set(laps_df.columns)):
            return None

        laps = laps_df.dropna(subset=["LapTime", "Driver", "Time"]).copy()
        if laps.empty:
            return None

        # ── Flyer lap filtering ─────────────────────────────────────────────
        flyer_mask = pd.Series(True, index=laps.index)
        if "IsAccurate" in laps.columns:
            flyer_mask &= (laps["IsAccurate"] == True)
        if "PitInTime" in laps.columns:
            flyer_mask &= laps["PitInTime"].isna()
        if "PitOutTime" in laps.columns:
            flyer_mask &= laps["PitOutTime"].isna()
        # Track status: 1 = green. Exclude yellow (2), SC (4), red (5), VSC (6/7).
        if "TrackStatus" in laps.columns:
            flyer_mask &= (~laps["TrackStatus"].astype(str).str.contains("2|4|5|6|7"))

        flyers = laps[flyer_mask].copy()
        if flyers.empty:
            return None

        flyers["LapTime_s"] = flyers["LapTime"].dt.total_seconds()
        flyers = flyers[flyers["LapTime_s"] > 0].copy()
        if flyers.empty:
            return None

        # Elapsed session time (minutes) at the moment each lap was set
        flyers["SessionMinutes"] = flyers["Time"].dt.total_seconds() / 60.0
        flyers = flyers.dropna(subset=["SessionMinutes"]).sort_values("SessionMinutes").copy()
        if flyers.empty:
            return None

        # Drop non-push laps using the 107% reference
        session_best = float(flyers["LapTime_s"].min())
        flyers = flyers[flyers["LapTime_s"] <= session_best * reference_percent].copy()
        if len(flyers) < MIN_FLYERS:
            return None

        # ── Driver pace normalisation (fixed effects) ───────────────────────
        # Subtracting each driver's median flyer leaves only their within-session
        # improvement, so the slope measures the track rather than which cars
        # happened to still be running. A driver with a single flyer carries no
        # within-driver information and is plotted but not fitted.
        field_median = float(flyers["LapTime_s"].median())
        driver_median = flyers.groupby("Driver")["LapTime_s"].transform("median")
        flyers["PaceAdjusted_s"] = flyers["LapTime_s"] - driver_median + field_median
        fit_mask = (flyers.groupby("Driver")["LapTime_s"].transform("size") >= 2).to_numpy()
        if int(fit_mask.sum()) < MIN_FLYERS:
            return None

        x_min = np.array(flyers["SessionMinutes"].values, dtype=float)
        y_sec = np.array(flyers["PaceAdjusted_s"].values, dtype=float)

        span_min = float(x_min.max() - x_min.min())
        if span_min <= 0:
            return None

        # ── Robust linear ramp rate ─────────────────────────────────────────
        fit = _robust_linear_fit(x_min[fit_mask], y_sec[fit_mask])
        if fit is None:
            return None
        slope_s_per_min, intercept_s, fit_inliers = fit
        inlier_mask = np.zeros(len(flyers), dtype=bool)
        inlier_mask[fit_mask] = fit_inliers
        flyers["IsTrendInlier"] = inlier_mask

        ramp_rate_ms_per_min = slope_s_per_min * 1000.0
        total_grip_gain_s = slope_s_per_min * span_min

        # ── Quadratic trend curve (rubbering-in usually saturates) ──────────
        x_in = x_min[inlier_mask]
        y_in = y_sec[inlier_mask]
        curve_x = np.linspace(float(x_min.min()), float(x_min.max()), 100)
        quad_coeffs = None
        if len(x_in) >= 5:
            try:
                quad_coeffs = tuple(float(c) for c in np.polyfit(x_in, y_in, 2))
                curve_y = np.polyval(quad_coeffs, curve_x)
            except Exception:
                quad_coeffs = None
        if quad_coeffs is None:
            curve_y = slope_s_per_min * curve_x + intercept_s

        # Coefficient of determination for the linear ramp on inliers
        r_squared = None
        try:
            pred_in = slope_s_per_min * x_in + intercept_s
            ss_res = float(np.sum((y_in - pred_in) ** 2))
            ss_tot = float(np.sum((y_in - np.mean(y_in)) ** 2))
            if ss_tot > 0:
                r_squared = round(1.0 - ss_res / ss_tot, 3)
        except Exception:
            r_squared = None

        # ── Track temperature profile ───────────────────────────────────────
        temp_profile = None
        temp_start = temp_end = None
        if _session_obj is not None:
            # hasattr() is inside the try: FastF1 exposes weather_data as a
            # property that raises when the session was loaded with weather=False,
            # and a non-AttributeError would otherwise escape and sink the
            # whole evolution model over a missing temperature trace.
            try:
                w_raw = getattr(_session_obj, "weather_data", None)
                if w_raw is not None and not w_raw.empty and "Time" in w_raw.columns and "TrackTemp" in w_raw.columns:
                    w_df = w_raw.dropna(subset=["Time", "TrackTemp"]).sort_values("Time").copy()
                    if not w_df.empty:
                        temp_profile = pd.DataFrame({
                            "SessionMinutes": w_df["Time"].dt.total_seconds() / 60.0,
                            "TrackTemp": w_df["TrackTemp"].astype(float),
                        })
                        temp_start = round(float(temp_profile["TrackTemp"].iloc[0]), 1)
                        temp_end = round(float(temp_profile["TrackTemp"].iloc[-1]), 1)
            except Exception:
                temp_profile = None

        # ── Condition classification ────────────────────────────────────────
        # Negative slope = lap times falling = track gripping up.
        if ramp_rate_ms_per_min <= -30:
            condition = "Rapidly Rubbering In"
        elif ramp_rate_ms_per_min <= -8:
            condition = "Gripping Up"
        elif ramp_rate_ms_per_min < 8:
            condition = "Stable Track"
        else:
            condition = "Track Degrading"

        stats = {
            "ramp_rate_ms_per_min": round(ramp_rate_ms_per_min, 1),
            "total_grip_gain_s": round(total_grip_gain_s, 3),
            "session_span_min": round(span_min, 1),
            "flyer_lap_count": int(len(flyers)),
            "inlier_count": int(inlier_mask.sum()),
            "driver_count": int(flyers["Driver"].nunique()),
            "session_best_s": round(session_best, 3),
            "r_squared": r_squared,
            "condition": condition,
            "track_temp_start": temp_start,
            "track_temp_end": temp_end,
        }

        return {
            "laps": flyers,
            "trend": {
                "curve_x": curve_x,
                "curve_y": np.asarray(curve_y, dtype=float),
                "slope_s_per_min": slope_s_per_min,
                "intercept_s": intercept_s,
                "quad_coeffs": quad_coeffs,
            },
            "temp_profile": temp_profile,
            "stats": stats,
        }
    except Exception:
        return None

def _build_multi_year_comparison(
    tel1: pd.DataFrame,
    tel2: pd.DataFrame,
    label1: str = "Era 1",
    label2: str = "Era 2",
    lap1_time_s: float = None,
    lap2_time_s: float = None
) -> dict | None:
    """
    Build multi-year historical lap comparison dataset aligning distance-based telemetry traces
    and computing era performance metrics (speed deltas, apex speeds, throttle ratios, delta time).
    """
    try:
        if tel1 is None or tel2 is None or tel1.empty or tel2.empty:
            return None

        if "Distance" not in tel1.columns or "Speed" not in tel1.columns:
            return None
        if "Distance" not in tel2.columns or "Speed" not in tel2.columns:
            return None

        t1 = tel1.sort_values("Distance").dropna(subset=["Distance", "Speed"]).copy()
        t2 = tel2.sort_values("Distance").dropna(subset=["Distance", "Speed"]).copy()

        if t1.empty or t2.empty:
            return None

        max_dist = min(t1["Distance"].max(), t2["Distance"].max())
        if max_dist <= 0:
            return None

        grid = np.linspace(0, max_dist, 500)
        speed1_interp = np.interp(grid, t1["Distance"], t1["Speed"])
        speed2_interp = np.interp(grid, t2["Distance"], t2["Speed"])

        speed_delta = speed1_interp - speed2_interp

        time_delta = None
        if "Time" in t1.columns and "Time" in t2.columns:
            try:
                t1_sec = t1["Time"].dt.total_seconds().values
                t2_sec = t2["Time"].dt.total_seconds().values
                time1_interp = np.interp(grid, t1["Distance"], t1_sec - t1_sec[0])
                time2_interp = np.interp(grid, t2["Distance"], t2_sec - t2_sec[0])
                time_delta = time1_interp - time2_interp
            except Exception:
                time_delta = None

        if time_delta is None:
            dx = grid[1] - grid[0]
            v1_ms = np.maximum(speed1_interp / 3.6, 1.0)
            v2_ms = np.maximum(speed2_interp / 3.6, 1.0)
            dt = (1.0 / v1_ms) - (1.0 / v2_ms)
            time_delta = np.cumsum(dt) * dx

        top_speed1 = float(t1["Speed"].max())
        top_speed2 = float(t2["Speed"].max())

        apex_speed1 = float(t1["Speed"].min())
        apex_speed2 = float(t2["Speed"].min())

        throttle_pct1 = float((t1["Throttle"] == 100).mean() * 100) if "Throttle" in t1.columns else None
        throttle_pct2 = float((t2["Throttle"] == 100).mean() * 100) if "Throttle" in t2.columns else None

        lap_delta_s = None
        if lap1_time_s is not None and lap2_time_s is not None:
            lap_delta_s = round(lap1_time_s - lap2_time_s, 3)

        return {
            "grid": grid,
            "speed1": speed1_interp,
            "speed2": speed2_interp,
            "speed_delta": speed_delta,
            "time_delta": time_delta,
            "stats": {
                "top_speed1": round(top_speed1, 1),
                "top_speed2": round(top_speed2, 1),
                "apex_speed1": round(apex_speed1, 1),
                "apex_speed2": round(apex_speed2, 1),
                "throttle_pct1": round(throttle_pct1, 1) if throttle_pct1 is not None else None,
                "throttle_pct2": round(throttle_pct2, 1) if throttle_pct2 is not None else None,
                "lap_delta_s": lap_delta_s,
                "label1": label1,
                "label2": label2,
            }
        }
    except Exception:
        return None


def _build_leaderboard(sess_k: str, laps_df: pd.DataFrame):
    """Return a ranked DataFrame of all drivers' fastest laps."""
    try:
        laps = laps_df.copy()
        laps = laps.dropna(subset=["LapTime", "Driver"])
        # Get each driver's fastest lap
        idx = laps.groupby("Driver")["LapTime"].idxmin()
        best = laps.loc[idx].copy().reset_index(drop=True)
        best["LapTimeSec"] = best["LapTime"].dt.total_seconds()
        best = best.sort_values("LapTimeSec").reset_index(drop=True)

        # Gap to P1
        p1_time = best["LapTimeSec"].iloc[0]
        best["GapToP1"] = best["LapTimeSec"] - p1_time

        # Format columns
        best["Pos"]      = best.index + 1
        best["Time"]     = best["LapTime"].apply(format_laptime)
        best["Gap"]      = best["GapToP1"].apply(
            lambda g: "—" if g == 0 else f"+{g:.3f}s"
        )
        best["Lap"]      = best["LapNumber"].astype(int)
        best["Compound"] = best["Compound"].fillna("?").astype(str).str.title()
        best["Top Speed (km/h)"] = best["SpeedST"].apply(
            lambda s: f"{s:.0f}" if pd.notna(s) else "—"
        )

        return best[["Pos", "Driver", "Time", "Gap", "Compound", "Lap", "Top Speed (km/h)"]]
    except Exception:
        return None


def _build_ideal_lap(sess_k: str, laps_df: pd.DataFrame) -> pd.DataFrame | None:
    """
    For every driver, find best S1, best S2, best S3 across all valid laps.
    Returns a DataFrame with columns:
        Driver, BestS1, BestS2, BestS3, TheoreticalBest,
        ActualBest, Delta, BestS1Lap, BestS2Lap, BestS3Lap
    sorted by TheoreticalBest ascending.
    """
    try:
        laps = laps_df.copy()
        needed = ["Driver", "LapNumber", "Sector1Time", "Sector2Time",
                  "Sector3Time", "LapTime"]
        laps = laps.dropna(subset=["Driver", "LapTime"])

        # Check sector columns exist and have at least some data
        for col in ["Sector1Time", "Sector2Time", "Sector3Time"]:
            if col not in laps.columns or laps[col].dropna().empty:
                return None

        records = []
        for drv, grp in laps.groupby("Driver"):
            s1 = grp.dropna(subset=["Sector1Time"])
            s2 = grp.dropna(subset=["Sector2Time"])
            s3 = grp.dropna(subset=["Sector3Time"])
            lt = grp.dropna(subset=["LapTime"])
            if s1.empty or s2.empty or s3.empty or lt.empty:
                continue

            best_s1_row = s1.loc[s1["Sector1Time"].idxmin()]
            best_s2_row = s2.loc[s2["Sector2Time"].idxmin()]
            best_s3_row = s3.loc[s3["Sector3Time"].idxmin()]

            best_s1 = best_s1_row["Sector1Time"].total_seconds()
            best_s2 = best_s2_row["Sector2Time"].total_seconds()
            best_s3 = best_s3_row["Sector3Time"].total_seconds()

            theoretical = best_s1 + best_s2 + best_s3
            actual_best = lt["LapTime"].min().total_seconds()
            delta = actual_best - theoretical

            records.append({
                "Driver":          str(drv),
                "BestS1":          best_s1,
                "BestS2":          best_s2,
                "BestS3":          best_s3,
                "TheoreticalBest": theoretical,
                "ActualBest":      actual_best,
                "Delta":           delta,
                "BestS1Lap":       int(best_s1_row["LapNumber"]),
                "BestS2Lap":       int(best_s2_row["LapNumber"]),
                "BestS3Lap":       int(best_s3_row["LapNumber"]),
            })

        if not records:
            return None

        df = pd.DataFrame(records).sort_values("TheoreticalBest").reset_index(drop=True)
        df["Pos"] = df.index + 1

        # Gap to theoretical pole (best theoretical lap overall)
        pole_time = df["TheoreticalBest"].iloc[0]
        df["GapToPole"] = df["TheoreticalBest"] - pole_time

        return df
    except Exception:
        return None


def _fmt_sec(s: float) -> str:
    """Format seconds as M:SS.mmm lap-time string."""
    m = int(s // 60)
    return f"{m}:{s % 60:06.3f}"


def _build_gap_data(sess_k: str, laps_df: pd.DataFrame, _session_obj=None):
    """Return a dict {driver: pd.Series(gap_seconds, index=lap_number)} for all drivers."""
    try:
        laps = laps_df.copy()
        # Only use valid laps with a recorded LapTime
        laps = laps.dropna(subset=["LapTime", "LapNumber", "Driver"])
        laps["LapTimeSec"] = laps["LapTime"].dt.total_seconds()
        # For each driver sort by lap number and compute cumulative race time
        gap_dict = {}
        for drv, grp in laps.groupby("Driver"):
            grp = grp.sort_values("LapNumber").copy()
            grp["CumTime"] = grp["LapTimeSec"].cumsum()
            gap_dict[drv] = grp.set_index("LapNumber")["CumTime"]
        if not gap_dict:
            return None, None
        # Build leader reference: at each lap, min cumulative time across drivers
        all_laps_idx = sorted({lap for s in gap_dict.values() for lap in s.index})
        leader_time = pd.Series(index=all_laps_idx, dtype=float)
        for lap in all_laps_idx:
            times_at_lap = [s.get(lap) for s in gap_dict.values() if lap in s.index]
            times_at_lap = [t for t in times_at_lap if t is not None]
            if times_at_lap:
                leader_time[lap] = min(times_at_lap)
        # Convert each driver's cumulative time to gap vs leader
        gap_to_leader = {}
        for drv, cum in gap_dict.items():
            gap = cum - leader_time.reindex(cum.index)
            gap_to_leader[drv] = gap
        # Also return track status by lap for shading
        try:
            ts = _session_obj.track_status.copy() if _session_obj is not None else None
            if ts is not None:
                ts["LapNumber"] = ts.index
        except Exception:
            ts = None
        return gap_to_leader, ts
    except Exception:
        return None, None


def _build_position_data(sess_k: str, laps_df: pd.DataFrame):
    """Return a dict {driver: pd.Series(position, index=lap_number)} for all drivers."""
    try:
        laps = laps_df.copy()
        laps = laps.dropna(subset=["LapNumber", "Position", "Driver"])
        laps["LapNumber"] = laps["LapNumber"].astype(int)
        laps["Position"]  = laps["Position"].astype(int)
        pos_dict = {}
        for drv, grp in laps.groupby("Driver"):
            grp = grp.sort_values("LapNumber")
            pos_dict[str(drv)] = grp.set_index("LapNumber")["Position"]
        return pos_dict if pos_dict else None
    except Exception:
        return None


def _get_telemetry_for_map(_lap, driver: str, sess_k: str):
    """Return merged position + car telemetry for a lap."""
    try:
        return _lap.get_telemetry()
    except Exception:
        return None


def _get_round(session):
    """Extract the integer championship `RoundNumber` from `session.event`, or `None` for testing/unknown."""
    try:
        ev = session.event
        if ev is not None and "RoundNumber" in ev:
            val = ev["RoundNumber"]
            if pd.notna(val):
                return int(val)
    except Exception:
        pass
    return None


@st.cache_data(show_spinner=False, ttl=3600)
def _build_grid_heatmap_data(sess_k: str, laps_df: pd.DataFrame, selected_drivers: list[str] | None = None, mode: str = "Sectors") -> dict | None:
    """
    Build multi-driver grid heatmap matrix data.
    Modes:
      - 'Sectors': Matrix of S1, S2, S3, Theoretical Best, Actual Best deltas (+seconds) vs grid best.
      - 'Laps': Matrix of Drivers x Laps deltas (+seconds) vs fastest lap time per lap.
      - 'Speed': Matrix of ST, I1, I2, FL speed deficits (km/h) vs top speed.
    """
    try:
        if laps_df is None or laps_df.empty:
            return None

        laps = laps_df.copy()
        laps = laps.dropna(subset=["Driver"])

        all_drivers = sorted(laps["Driver"].unique().tolist())
        if selected_drivers:
            drivers = [d for d in selected_drivers if d in all_drivers]
        else:
            drivers = all_drivers

        if not drivers:
            return None

        if mode == "Sectors":
            sector_cols = ["Sector1Time", "Sector2Time", "Sector3Time", "LapTime"]
            for col in ["Sector1Time", "Sector2Time", "Sector3Time"]:
                if col not in laps.columns or laps[col].dropna().empty:
                    return None

            records = []
            for drv in drivers:
                grp = laps[laps["Driver"] == drv]
                s1 = grp["Sector1Time"].dropna()
                s2 = grp["Sector2Time"].dropna()
                s3 = grp["Sector3Time"].dropna()
                lt = grp["LapTime"].dropna()

                if s1.empty or s2.empty or s3.empty or lt.empty:
                    continue

                b1 = s1.min().total_seconds()
                b2 = s2.min().total_seconds()
                b3 = s3.min().total_seconds()
                theo = b1 + b2 + b3
                act = lt.min().total_seconds()

                records.append({
                    "Driver": drv,
                    "S1": b1,
                    "S2": b2,
                    "S3": b3,
                    "Theoretical": theo,
                    "Actual": act,
                })

            if not records:
                return None

            df = pd.DataFrame(records)
            drv_order = df["Driver"].tolist()

            min_s1 = df["S1"].min()
            min_s2 = df["S2"].min()
            min_s3 = df["S3"].min()
            min_theo = df["Theoretical"].min()
            min_act = df["Actual"].min()

            delta_mat = np.zeros((len(df), 5))
            value_mat = []

            for i, row in df.iterrows():
                d_s1 = row["S1"] - min_s1
                d_s2 = row["S2"] - min_s2
                d_s3 = row["S3"] - min_s3
                d_theo = row["Theoretical"] - min_theo
                d_act = row["Actual"] - min_act

                delta_mat[i] = [d_s1, d_s2, d_s3, d_theo, d_act]
                value_mat.append([
                    f"{row['S1']:.3f}s",
                    f"{row['S2']:.3f}s",
                    f"{row['S3']:.3f}s",
                    f"{row['Theoretical']:.3f}s",
                    f"{row['Actual']:.3f}s",
                ])

            return {
                "drivers": drv_order,
                "columns": ["Sector 1", "Sector 2", "Sector 3", "Theoretical Best", "Actual Best"],
                "deltas": delta_mat,
                "values": value_mat,
                "best_values": [min_s1, min_s2, min_s3, min_theo, min_act],
            }

        elif mode == "Laps":
            laps = laps.dropna(subset=["LapNumber", "LapTime"])
            if laps.empty:
                return None

            laps["LapNumber"] = laps["LapNumber"].astype(int)
            laps["LapTime_s"] = laps["LapTime"].apply(lambda t: t.total_seconds() if pd.notna(t) else np.nan)
            laps = laps.dropna(subset=["LapTime_s"])

            max_lap = min(int(laps["LapNumber"].max()), 75)
            lap_range = list(range(1, max_lap + 1))

            pvt = laps.pivot_table(index="Driver", columns="LapNumber", values="LapTime_s", aggfunc="min")
            pvt = pvt.reindex(index=drivers, columns=lap_range)

            # Drop laps with no data across all selected drivers
            pvt = pvt.dropna(how="all", axis=1)
            if pvt.empty:
                return None

            valid_laps = pvt.columns.tolist()
            lap_bests = pvt.min(axis=0)

            delta_df = pvt.sub(lap_bests, axis=1)
            delta_mat = delta_df.fillna(np.nan).to_numpy()

            value_mat = []
            for drv in drivers:
                row_vals = []
                for lap_num in valid_laps:
                    val = pvt.loc[drv, lap_num] if drv in pvt.index else np.nan
                    if pd.notna(val):
                        m = int(val // 60)
                        s = val % 60
                        row_vals.append(f"{m}:{s:06.3f}" if m > 0 else f"{s:.3f}s")
                    else:
                        row_vals.append("—")
                value_mat.append(row_vals)

            return {
                "drivers": drivers,
                "columns": [f"Lap {l}" for l in valid_laps],
                "deltas": delta_mat,
                "values": value_mat,
                "best_values": lap_bests.tolist(),
            }

        elif mode == "Speed":
            speed_cols = ["SpeedST", "SpeedI1", "SpeedI2", "SpeedFL"]
            available = [c for c in speed_cols if c in laps.columns and not laps[c].dropna().empty]
            if not available:
                return None

            records = []
            for drv in drivers:
                grp = laps[laps["Driver"] == drv]
                row = {"Driver": drv}
                for col in available:
                    sp = grp[col].dropna()
                    row[col] = sp.max() if not sp.empty else np.nan
                records.append(row)

            df = pd.DataFrame(records)
            drv_order = df["Driver"].tolist()

            col_labels = [c.replace("Speed", "") + " Speed" for c in available]
            max_speeds = [df[c].max() for c in available]

            delta_mat = np.zeros((len(df), len(available)))
            value_mat = []

            for i, row in df.iterrows():
                row_deltas = []
                row_vals = []
                for j, col in enumerate(available):
                    val = row[col]
                    max_val = max_speeds[j]
                    if pd.notna(val) and pd.notna(max_val):
                        defic = max_val - val  # Speed deficit in km/h (positive value means slower than top speed)
                        row_deltas.append(defic)
                        row_vals.append(f"{val:.0f} km/h")
                    else:
                        row_deltas.append(np.nan)
                        row_vals.append("—")
                delta_mat[i] = row_deltas
                value_mat.append(row_vals)

            return {
                "drivers": drv_order,
                "columns": col_labels,
                "deltas": delta_mat,
                "values": value_mat,
                "best_values": max_speeds,
            }

        return None
    except Exception:
        return None


@st.cache_data(show_spinner=False, ttl=3600)
def _build_race_control_messages(sess_k: str, _sess_obj) -> pd.DataFrame | None:
    """Parse race_control_messages from the session into a clean DataFrame of flag events."""
    try:
        rc = getattr(_sess_obj, "race_control_messages", None)
        if rc is None or (hasattr(rc, "empty") and rc.empty):
            return None

        df = pd.DataFrame(rc).copy()
        if df.empty:
            return None

        # Normalise column names. FastF1 and the free-API sessions call the lap
        # column "Lap"; the feed and the flag bands read "LapNumber" (#215)
        df.columns = [c.strip() for c in df.columns]
        if "LapNumber" not in df.columns and "Lap" in df.columns:
            df = df.rename(columns={"Lap": "LapNumber"})

        # Keep relevant columns that are commonly present
        keep_cols = [c for c in ["Time", "LapNumber", "Category", "Message", "Flag", "Scope", "Sector", "RacingNumber", "Status"]
                     if c in df.columns]
        df = df[keep_cols].copy()

        # Compute LapNumber as int where available
        if "LapNumber" in df.columns:
            df["LapNumber"] = pd.to_numeric(df["LapNumber"], errors="coerce")

        # Classify flag type for colouring/filtering
        def _classify(row) -> str:
            msg = str(row.get("Message", "")).upper().strip()
            flag = str(row.get("Flag", "")).upper()
            # CHANGE (#215): VSC first, as "VIRTUAL SAFETY CAR DEPLOYED" also contains
            # "SAFETY CAR DEPLOYED"; race control also writes it "VSC DEPLOYED". The
            # end calls count as CLEAR, so the flag bands on lap charts stop there.
            if msg.startswith("VSC") or "VIRTUAL SAFETY CAR" in msg or flag == "VSC":
                return "CLEAR" if "ENDING" in msg else "VIRTUAL SAFETY CAR"
            if "SAFETY CAR IN THIS LAP" in msg:
                return "CLEAR"
            if "SAFETY CAR DEPLOYED" in msg or flag == "SC":
                return "SAFETY CAR"
            if "RED FLAG" in msg or flag == "RED":
                return "RED FLAG"
            if "YELLOW" in msg or flag == "YELLOW":
                return "YELLOW FLAG"
            if "CLEAR" in msg or flag == "CLEAR" or "RESUME" in msg:
                return "CLEAR"
            if "INVESTIGAT" in msg or "NOTED" in msg or "PENALTY" in msg:
                return "INVESTIGATION"
            return "INFO"

        df["FlagType"] = df.apply(_classify, axis=1)

        return df.reset_index(drop=True)
    except Exception:
        return None


# ── Multi-Format Telemetry Data Exporters ────────────────────────────────────

def _build_export_telemetry_df(driver: str, tel_df: pd.DataFrame | None, lap_obj: dict | pd.Series | None = None) -> pd.DataFrame | None:
    """Merge lap metadata, compound info, and sector times into a structured telemetry DataFrame."""
    if tel_df is None or (hasattr(tel_df, "empty") and tel_df.empty):
        return None
    try:
        export_cols = [c for c in
                       ["Distance", "Speed", "Throttle", "Brake", "RPM", "nGear", "DRS",
                        "X", "Y", "Z", "Time", "SessionTime"]
                       if c in tel_df.columns]
        df = tel_df[export_cols].copy()
        if "nGear" in df.columns:
            df = df.rename(columns={"nGear": "Gear"})

        # Resolve lap metadata
        lap_num = ""
        lap_time_str = ""
        compound_str = ""
        if lap_obj is not None:
            try:
                ln = lap_obj.get("LapNumber") if hasattr(lap_obj, "get") else getattr(lap_obj, "LapNumber", None)
                if ln is not None and pd.notna(ln):
                    lap_num = int(ln)
            except Exception:
                lap_num = ""
            try:
                lt = lap_obj.get("LapTime") if hasattr(lap_obj, "get") else getattr(lap_obj, "LapTime", None)
                if lt is not None and pd.notna(lt):
                    lap_time_str = format_laptime(lt)
            except Exception:
                lap_time_str = ""
            try:
                cmp_val = lap_obj.get("Compound") if hasattr(lap_obj, "get") else getattr(lap_obj, "Compound", None)
                if cmp_val is not None and pd.notna(cmp_val):
                    compound_str = str(cmp_val).title()
                else:
                    compound_str = "?"
            except Exception:
                compound_str = "?"

        df.insert(0, "Driver", str(driver))
        df.insert(1, "LapNumber", lap_num)
        df.insert(2, "LapTime", lap_time_str)
        df.insert(3, "Compound", compound_str)

        # Sector times formatted as seconds (3 dp)
        for _scol, _slabel in [
            ("Sector1Time", "Sector1Time_s"),
            ("Sector2Time", "Sector2Time_s"),
            ("Sector3Time", "Sector3Time_s"),
        ]:
            _sval = (lap_obj.get(_scol) if hasattr(lap_obj, "get") else getattr(lap_obj, _scol, None)) if lap_obj is not None else None
            try:
                _ssec = round(_sval.total_seconds(), 3) if _sval is not None and pd.notna(_sval) else ""
            except Exception:
                _ssec = ""
            df.insert(4, _slabel, _ssec)

        return df.reset_index(drop=True)
    except Exception:
        return None


def _build_export_csv(driver: str, tel_df: pd.DataFrame | None, lap_obj: dict | pd.Series | None = None) -> bytes:
    """Export unified telemetry and lap metadata as CSV bytes."""
    try:
        df = _build_export_telemetry_df(driver, tel_df, lap_obj)
        if df is None or df.empty:
            return b""
        return df.to_csv(index=False).encode("utf-8")
    except Exception:
        return b""


def _build_export_parquet(driver: str, tel_df: pd.DataFrame | None, lap_obj: dict | pd.Series | None = None) -> bytes:
    """Export unified telemetry and lap metadata as Apache Parquet binary bytes."""
    try:
        df = _build_export_telemetry_df(driver, tel_df, lap_obj)
        if df is None or df.empty:
            return b""
        df_pq = df.copy()
        # Coerce mixed/object metadata columns to string for clean Arrow schema serialization
        for col in ["Driver", "LapTime", "Compound"]:
            if col in df_pq.columns:
                df_pq[col] = df_pq[col].astype(str)
        # Convert numeric columns where possible
        for col in ["LapNumber", "Sector1Time_s", "Sector2Time_s", "Sector3Time_s"]:
            if col in df_pq.columns:
                df_pq[col] = pd.to_numeric(df_pq[col], errors="coerce")
        buf = io.BytesIO()
        df_pq.to_parquet(buf, index=False, engine="pyarrow")
        return buf.getvalue()
    except Exception:
        return b""


def _build_export_json(driver: str, tel_df: pd.DataFrame | None, lap_obj: dict | pd.Series | None = None, indent: int = 2) -> bytes:
    """Export unified telemetry and lap metadata as formatted JSON bytes."""
    try:
        df = _build_export_telemetry_df(driver, tel_df, lap_obj)
        if df is None or df.empty:
            return b""
        df_js = df.copy()
        # Convert timedeltas to float seconds for intuitive JSON consumption
        for t_col in ["Time", "SessionTime"]:
            if t_col in df_js.columns and pd.api.types.is_timedelta64_dtype(df_js[t_col]):
                df_js[t_col] = df_js[t_col].dt.total_seconds()
        return df_js.to_json(orient="records", indent=indent).encode("utf-8")
    except Exception:
        return b""


def _calculate_braking_metrics(df: pd.DataFrame | None, apex_dist: float) -> dict:
    """
    Calculate braking dynamics and trail-braking metrics around a circuit corner apex.
    Returns:
        dict with initial_brake_dist, peak_decel, trail_brake_release, trail_braking_dist,
        brake_to_throttle_ms, apex_speed, entry_speed, and df_processed.
    """
    metrics = {
        "initial_brake_dist": None,
        "peak_decel": None,
        "trail_brake_release": None,
        "trail_braking_dist": None,
        "brake_to_throttle_ms": None,
        "apex_speed": None,
        "entry_speed": None,
        "df_processed": None,
    }
    if df is None or df.empty or not {"Distance", "Speed", "Time"}.issubset(df.columns):
        return metrics

    try:
        df_calc = df.copy()
        df_calc["DistToApex"] = df_calc["Distance"] - apex_dist

        # Compute time delta in seconds
        if pd.api.types.is_timedelta64_dtype(df_calc["Time"]):
            dt = df_calc["Time"].dt.total_seconds().diff()
        else:
            dt = pd.to_numeric(df_calc["Time"], errors="coerce").diff()

        dt = dt.replace(0, np.nan)
        dv = df_calc["Speed"].diff() / 3.6  # km/h to m/s
        accel_ms2 = dv / dt
        # G force (negative is deceleration)
        df_calc["G_Force"] = (accel_ms2 / 9.81).rolling(window=3, min_periods=1, center=True).mean().clip(-6.0, 2.5)

        # Apex speed
        metrics["apex_speed"] = float(df_calc["Speed"].min())

        pre_apex = df_calc[df_calc["Distance"] <= apex_dist]
        if "Brake" in df_calc.columns and not pre_apex.empty:
            # Handle both boolean (0/1) and analog (0-100) Brake channels
            brake_thresh = 0 if df_calc["Brake"].max() <= 1.0 else 5
            brake_active = pre_apex[pre_apex["Brake"] > brake_thresh]

            if not brake_active.empty:
                init_brake = brake_active.iloc[0]
                init_d = float(init_brake["Distance"])
                metrics["initial_brake_dist"] = float(apex_dist - init_d)
                metrics["entry_speed"] = float(init_brake["Speed"])

                # Peak deceleration during braking phase
                braking_phase = df_calc[(df_calc["Distance"] >= init_d) & (df_calc["Distance"] <= apex_dist + 20)]
                if not braking_phase.empty and "G_Force" in braking_phase.columns and not braking_phase["G_Force"].isna().all():
                    metrics["peak_decel"] = float(braking_phase["G_Force"].min())

                # Trail braking release (first point after initial braking where brake <= threshold)
                after_init = pre_apex[pre_apex["Distance"] > init_d]
                brake_release = after_init[after_init["Brake"] <= brake_thresh]
                if not brake_release.empty:
                    release_pt = brake_release.iloc[0]
                    release_d = float(release_pt["Distance"])
                    metrics["trail_brake_release"] = float(apex_dist - release_d)
                    metrics["trail_braking_dist"] = float(release_d - init_d)

                    # Brake to throttle transition
                    after_release = df_calc[df_calc["Distance"] >= release_d]
                    if "Throttle" in after_release.columns:
                        throttle_active = after_release[after_release["Throttle"] > 5]
                        if not throttle_active.empty:
                            throttle_pt = throttle_active.iloc[0]
                            if pd.api.types.is_timedelta64_dtype(df_calc["Time"]):
                                trans_time = (throttle_pt["Time"] - release_pt["Time"]).total_seconds() * 1000.0
                            else:
                                trans_time = (float(throttle_pt["Time"]) - float(release_pt["Time"])) * 1000.0
                            if 0 <= trans_time <= 2500:
                                metrics["brake_to_throttle_ms"] = float(trans_time)

        metrics["df_processed"] = df_calc
        return metrics
    except Exception:
        return metrics


# ── Review notes (#155): Corner Exit Traction & Throttle Pick-Up Aggression ──
# Merged from the former code_review_issue_155.md. The feature (PR #182) shipped without a
# review; validating it on the 2024 Bahrain Race fastest laps of VER and LEC found two defects.
#  1. Flat-out corners were scored as traction events. At T3/T12/T15 throttle stays 88-100%
#     through the apex, so the first sample above 5% was also the full-throttle sample: ramp
#     0.00 %/m and a fabricated score of ~75 (50 base + capped distance bonus).
#  2. Same-sample pick-ups. VER T5 showed init = full = -1.3 m (flat out, with a lift only at
#     +12 m for the T6 kink - a +/-35 m window wrongly picked that lift up, hence the tight
#     +/-10 m window, or the nearest sample since samples are ~13 m apart at 240 km/h). A
#     genuine closed-to-full pick-up between two samples would also give 0 %/m, so the ramp is
#     now measured from the preceding sample (0->100% over one 5 m sample = 20 %/m, unit-tested).
# After the fix T3, T5 (VER), T12 and T15 report flat_out with no pick-up metrics or score and
# no corner reports a 0 %/m ramp. LEC's T5 is still scored (lift, 0.08 %/m, 1 hesitation,
# score 29) - a real difference from VER being flat.
#  - Threshold: 85% within +/-10 m of the apex. Bahrain T12 (88% minimum) is a breath; real
#    lifts sit well below (T2 72-77%, T7 55-70%). Boundary unit-tested at 90% (flat) and 60%.
#  - The score is computed last (it needs the final oversteer count) and only when a pick-up
#    was observed. Exit speed, peak exit G and oversteer no longer depend on a pick-up.
#  - FastF1 car data has no Steering channel, so oversteer_corrections_count is None on real
#    data; the UI never renders it and the score only penalises truthy counts.
# Minimum throttle (%) within 10m of the apex for a corner to count as taken flat out.
# Lifts to ~88% (e.g. Bahrain T12) are a breath, not a traction pick-up.
FLAT_OUT_THROTTLE_PCT = 85.0


def _calculate_traction_metrics(df: pd.DataFrame | None, apex_dist: float) -> dict:
    """
    Calculate corner exit traction dynamics and throttle pick-up aggression metrics around a corner apex.
    Returns:
        dict with:
            apex_dist: float
            apex_speed: float | None
            dist_to_initial_throttle: float | None (meters from apex to initial throttle > 5%)
            initial_throttle_speed: float | None (speed at initial throttle pick-up)
            dist_to_full_throttle: float | None (meters from apex to full throttle >= 98%)
            full_throttle_speed: float | None (speed at full throttle)
            throttle_application_dist: float | None (meters from initial to full throttle)
            throttle_application_time: float | None (seconds from initial to full throttle)
            throttle_ramp_rate: float | None (% throttle per meter)
            throttle_gradient: float | None (% throttle per second)
            hesitation_count: int (count of throttle modulations / lifts)
            hesitations: list of hesitation dicts
            oversteer_corrections_count: int | None (count of counter-steer corrections)
            exit_speed_100m: float | None (speed 100m post-apex)
            peak_exit_accel_g: float | None (peak longitudinal acceleration in G)
            traction_aggression_score: float | None (composite 0-100 score; None if no pick-up)
            flat_out: bool (throttle stayed >= FLAT_OUT_THROTTLE_PCT within 10m of the apex)
            df_processed: pd.DataFrame | None (processed telemetry slice)
    """
    metrics = {
        "apex_dist": float(apex_dist) if apex_dist is not None else None,
        "apex_speed": None,
        "dist_to_initial_throttle": None,
        "initial_throttle_speed": None,
        "dist_to_full_throttle": None,
        "full_throttle_speed": None,
        "throttle_application_dist": None,
        "throttle_application_time": None,
        "throttle_ramp_rate": None,
        "throttle_gradient": None,
        "hesitation_count": 0,
        "hesitations": [],
        "oversteer_corrections_count": 0,
        "exit_speed_100m": None,
        "peak_exit_accel_g": None,
        "traction_aggression_score": None,
        "flat_out": False,
        "df_processed": None,
    }
    if df is None or df.empty or not {"Distance", "Speed", "Time"}.issubset(df.columns):
        return metrics

    try:
        df_calc = df.copy()
        df_calc["DistToApex"] = df_calc["Distance"] - apex_dist

        # Compute dt and longitudinal acceleration / G force
        if pd.api.types.is_timedelta64_dtype(df_calc["Time"]):
            dt = df_calc["Time"].dt.total_seconds().diff()
        else:
            dt = pd.to_numeric(df_calc["Time"], errors="coerce").diff()

        dt = dt.replace(0, np.nan)
        dv = df_calc["Speed"].diff() / 3.6  # km/h to m/s
        accel_ms2 = dv / dt
        df_calc["G_Force"] = (accel_ms2 / 9.81).rolling(window=3, min_periods=1, center=True).mean().clip(-6.0, 3.5)

        # Apex speed (minimum speed within 35m of apex or global minimum)
        apex_zone = df_calc[(df_calc["DistToApex"] >= -35) & (df_calc["DistToApex"] <= 35)]
        if not apex_zone.empty:
            metrics["apex_speed"] = float(apex_zone["Speed"].min())
        else:
            metrics["apex_speed"] = float(df_calc["Speed"].min())

        if "Throttle" in df_calc.columns and not df_calc["Throttle"].isna().all():
            th_raw = pd.to_numeric(df_calc["Throttle"], errors="coerce").fillna(0.0)
            # Handle normalized (0..1) vs percentage (0..100) throttle
            th_max = float(th_raw.max()) if not th_raw.empty else 0.0
            if th_max <= 1.0 and th_max > 0:
                df_calc["Throttle_Pct"] = th_raw * 100.0
            else:
                df_calc["Throttle_Pct"] = th_raw
        else:
            df_calc["Throttle_Pct"] = 0.0

        # Flat-out corner: throttle at the apex never drops below the threshold, so there is
        # no pick-up phase to measure. Pick-up metrics and the score stay None. The window is
        # kept tight so a lift for the *next* corner (e.g. Bahrain T5 -> T6) is not counted;
        # at high speed samples can be >10m apart, so fall back to the nearest sample.
        apex_th = df_calc.loc[df_calc["DistToApex"].abs() <= 10, "Throttle_Pct"]
        if apex_th.empty:
            apex_th = df_calc.loc[[df_calc["DistToApex"].abs().idxmin()], "Throttle_Pct"]
        metrics["flat_out"] = bool(float(apex_th.min()) >= FLAT_OUT_THROTTLE_PCT)

        # Post-apex acceleration zone (starting 10m before apex to allow early throttle application)
        post_apex = df_calc[df_calc["DistToApex"] >= -10].copy()
        if not metrics["flat_out"] and not post_apex.empty and "Throttle_Pct" in post_apex.columns:
            # Initial throttle application: first point where Throttle > 5%
            th_active = post_apex[post_apex["Throttle_Pct"] > 5.0]
            if not th_active.empty:
                init_row = th_active.iloc[0]
                init_d = float(init_row["Distance"])
                init_dist_apex = float(init_d - apex_dist)
                metrics["dist_to_initial_throttle"] = init_dist_apex
                metrics["initial_throttle_speed"] = float(init_row["Speed"])

                # Look forward from initial throttle application
                after_init = post_apex[post_apex["Distance"] >= init_d]
                max_post_th = float(after_init["Throttle_Pct"].max())
                # Full throttle threshold
                if max_post_th >= 98.0:
                    full_thresh = 98.0
                elif max_post_th >= 90.0:
                    full_thresh = max_post_th - 1.5
                else:
                    full_thresh = max(10.0, max_post_th - 0.5)

                full_active = after_init[after_init["Throttle_Pct"] >= full_thresh]
                if not full_active.empty:
                    full_row = full_active.iloc[0]
                    full_d = float(full_row["Distance"])
                    metrics["dist_to_full_throttle"] = float(full_d - apex_dist)
                    metrics["full_throttle_speed"] = float(full_row["Speed"])

                    # A snap pick-up can go from closed to full between two samples, making
                    # init_row and full_row the same point. Measure the ramp from the
                    # preceding sample instead of reporting a 0 %/m ramp.
                    ramp_start = init_row
                    if full_row.name == init_row.name:
                        pos = df_calc.index.get_loc(init_row.name)
                        if isinstance(pos, int) and pos > 0:
                            ramp_start = df_calc.iloc[pos - 1]
                    start_d = float(ramp_start["Distance"])

                    app_dist = max(0.5, full_d - start_d)
                    metrics["throttle_application_dist"] = float(app_dist)

                    if pd.api.types.is_timedelta64_dtype(df_calc["Time"]):
                        app_time = (full_row["Time"] - ramp_start["Time"]).total_seconds()
                    else:
                        app_time = float(full_row["Time"]) - float(ramp_start["Time"])
                    app_time = max(0.01, app_time)
                    metrics["throttle_application_time"] = float(app_time)

                    th_delta = float(full_row["Throttle_Pct"] - ramp_start["Throttle_Pct"])
                    metrics["throttle_ramp_rate"] = float(th_delta / app_dist)  # %/m
                    metrics["throttle_gradient"] = float(th_delta / app_time)   # %/s

                    accel_zone = after_init[(after_init["Distance"] >= init_d) & (after_init["Distance"] <= full_d)]
                else:
                    accel_zone = after_init

                # Detect hesitations / throttle modulations
                hesitations = []
                if not accel_zone.empty:
                    peak_th = -1.0
                    peak_d = init_d
                    dropped = False
                    drop_val = 0.0
                    for _, r in accel_zone.iterrows():
                        curr_th = float(r["Throttle_Pct"])
                        curr_d = float(r["Distance"])
                        curr_spd = float(r["Speed"])
                        if curr_th > peak_th:
                            if dropped and drop_val >= 3.5:
                                hesitations.append({
                                    "distance": peak_d,
                                    "dist_to_apex": float(peak_d - apex_dist),
                                    "throttle_before": float(peak_th),
                                    "throttle_drop": float(drop_val),
                                    "speed": curr_spd,
                                })
                                dropped = False
                                drop_val = 0.0
                            peak_th = curr_th
                            peak_d = curr_d
                        elif peak_th - curr_th >= 3.5:
                            dropped = True
                            drop_val = max(drop_val, peak_th - curr_th)

                    if dropped and drop_val >= 3.5:
                        hesitations.append({
                            "distance": peak_d,
                            "dist_to_apex": float(peak_d - apex_dist),
                            "throttle_before": float(peak_th),
                            "throttle_drop": float(drop_val),
                            "speed": float(accel_zone.iloc[-1]["Speed"]),
                        })

                metrics["hesitation_count"] = len(hesitations)
                metrics["hesitations"] = hesitations

        # Oversteer corrections detection
        has_steering = False
        oversteer_count = 0
        if "Steering" in df_calc.columns:
            st_series = pd.to_numeric(df_calc["Steering"], errors="coerce")
            if not st_series.isna().all() and st_series.abs().max() > 1.0:
                has_steering = True
                st_zone = df_calc[(df_calc["Distance"] >= apex_dist) & (df_calc["Distance"] <= apex_dist + 150)]
                if len(st_zone) >= 4:
                    st_vals = pd.to_numeric(st_zone["Steering"], errors="coerce").fillna(0.0).values
                    initial_sign = np.sign(np.mean(st_vals[:min(len(st_vals), 5)]))
                    if initial_sign != 0:
                        diff_st = np.diff(st_vals) * initial_sign
                        c_count = 0
                        i = 0
                        while i < len(diff_st) - 1:
                            if diff_st[i] < -2.5:
                                c_count += 1
                                i += 3
                            else:
                                i += 1
                        oversteer_count = c_count
        metrics["oversteer_corrections_count"] = oversteer_count if has_steering else None

        # Exit speed at 100m post-apex
        post_100 = df_calc[df_calc["DistToApex"] >= 100]
        if not post_100.empty:
            metrics["exit_speed_100m"] = float(post_100.iloc[0]["Speed"])

        # Peak exit acceleration (G)
        exit_g_zone = df_calc[(df_calc["DistToApex"] >= 0) & (df_calc["DistToApex"] <= 200)]
        if not exit_g_zone.empty and "G_Force" in exit_g_zone.columns:
            valid_g = exit_g_zone["G_Force"].dropna()
            if not valid_g.empty:
                metrics["peak_exit_accel_g"] = float(valid_g.max())

        # Traction Aggression Score (10..99) — only meaningful when a pick-up was observed
        if metrics["dist_to_initial_throttle"] is not None:
            score = 50.0
            if metrics["throttle_ramp_rate"] is not None:
                score += min(30.0, metrics["throttle_ramp_rate"] * 15.0)
            if metrics["dist_to_full_throttle"] is not None:
                score += max(-15.0, min(25.0, (75.0 - metrics["dist_to_full_throttle"]) * 0.5))
            score -= metrics["hesitation_count"] * 7.0
            if metrics["oversteer_corrections_count"]:
                score -= metrics["oversteer_corrections_count"] * 5.0
            metrics["traction_aggression_score"] = float(np.clip(score, 10.0, 99.0))

        metrics["df_processed"] = df_calc
        return metrics
    except Exception:
        return metrics


def _calculate_gear_shift_metrics(tel_df: pd.DataFrame | None) -> dict:
    """
    Calculate powertrain metrics, gear shift events, and gear usage distributions.
    Returns:
        dict with avg_rpm, max_rpm, total_upshifts, total_downshifts, total_shifts,
        short_shifts_count, redline_shifts_count, upshift_rpm_mean,
        gear_distribution (dict mapping gear 1..8 to % distance),
        shifts_df (DataFrame of individual shift events with Distance, RPM, Speed, from_gear, to_gear, type, is_short_shift),
        df_processed (DataFrame with Gear, RPM, Distance).
    """
    default_dist = {g: 0.0 for g in range(1, 9)}
    metrics = {
        "avg_rpm": None,
        "max_rpm": None,
        "total_upshifts": 0,
        "total_downshifts": 0,
        "total_shifts": 0,
        "short_shifts_count": 0,
        "redline_shifts_count": 0,
        "upshift_rpm_mean": None,
        "gear_distribution": default_dist,
        "shifts_df": pd.DataFrame(),
        "df_processed": None,
    }
    if tel_df is None or tel_df.empty:
        return metrics

    try:
        df = tel_df.copy()
        gear_col = "Gear" if "Gear" in df.columns else ("nGear" if "nGear" in df.columns else None)
        if not gear_col or "RPM" not in df.columns or "Distance" not in df.columns:
            return metrics

        df["Gear"] = pd.to_numeric(df[gear_col], errors="coerce").fillna(0).astype(int)
        df["RPM"] = pd.to_numeric(df["RPM"], errors="coerce")
        df["Distance"] = pd.to_numeric(df["Distance"], errors="coerce")
        df = df.dropna(subset=["RPM", "Distance"]).reset_index(drop=True)

        if df.empty:
            return metrics

        valid_rpm = df[df["RPM"] > 2000]["RPM"]
        if not valid_rpm.empty:
            metrics["avg_rpm"] = float(valid_rpm.mean())
            metrics["max_rpm"] = float(valid_rpm.max())
        else:
            metrics["avg_rpm"] = float(df["RPM"].mean())
            metrics["max_rpm"] = float(df["RPM"].max())

        df["Dist_Delta"] = df["Distance"].diff().fillna(0).clip(lower=0)
        total_dist = df["Dist_Delta"].sum()
        gear_dist = {}
        if total_dist > 0:
            for g in range(1, 9):
                g_dist = df[df["Gear"] == g]["Dist_Delta"].sum()
                gear_dist[g] = round(float((g_dist / total_dist) * 100.0), 1)
        else:
            gear_dist = default_dist
        metrics["gear_distribution"] = gear_dist

        df["Gear_Diff"] = df["Gear"].diff().fillna(0).astype(int)
        shift_indices = df[df["Gear_Diff"] != 0].index.tolist()

        shifts_records = []
        short_shifts = 0
        redline_shifts = 0
        upshift_rpms = []

        for idx in shift_indices:
            if idx == 0:
                continue
            prev_gear = int(df.loc[idx - 1, "Gear"])
            new_gear = int(df.loc[idx, "Gear"])
            if prev_gear == new_gear or prev_gear <= 0 or new_gear <= 0:
                continue

            dist = float(df.loc[idx, "Distance"])
            speed = float(df.loc[idx, "Speed"]) if "Speed" in df.columns else 0.0
            rpm_pre = float(df.loc[idx - 1, "RPM"])
            rpm_post = float(df.loc[idx, "RPM"])
            throttle = float(df.loc[idx - 1, "Throttle"]) if "Throttle" in df.columns else 100.0

            if new_gear > prev_gear:
                shift_type = "upshift"
                upshift_rpms.append(rpm_pre)
                is_short = bool(rpm_pre < 11000 and throttle > 60 and prev_gear >= 2)
                is_redline = bool(rpm_pre >= 11800)
                if is_short:
                    short_shifts += 1
                if is_redline:
                    redline_shifts += 1
            else:
                shift_type = "downshift"
                is_short = False
                is_redline = False

            shifts_records.append({
                "Distance": dist,
                "Speed": speed,
                "RPM": rpm_pre,
                "RPM_Post": rpm_post,
                "from_gear": prev_gear,
                "to_gear": new_gear,
                "type": shift_type,
                "is_short_shift": is_short,
                "is_redline": is_redline,
            })

        shifts_df = pd.DataFrame(shifts_records)
        metrics["shifts_df"] = shifts_df

        upshifts_count = len([s for s in shifts_records if s["type"] == "upshift"])
        downshifts_count = len([s for s in shifts_records if s["type"] == "downshift"])
        metrics["total_upshifts"] = upshifts_count
        metrics["total_downshifts"] = downshifts_count
        metrics["total_shifts"] = upshifts_count + downshifts_count
        metrics["short_shifts_count"] = short_shifts
        metrics["redline_shifts_count"] = redline_shifts

        if upshift_rpms:
            metrics["upshift_rpm_mean"] = float(np.mean(upshift_rpms))

        metrics["df_processed"] = df
        return metrics
    except Exception:
        return metrics


# ── Speed Trap & Intermediate Velocity Radar Breakdown ─────────────────────

POWER_UNIT_SUPPLIERS: dict[str, str] = {
    # Ferrari
    "Ferrari": "Ferrari",
    "Scuderia Ferrari": "Ferrari",
    "Haas": "Ferrari",
    "Haas F1 Team": "Ferrari",
    "MoneyGram Haas F1 Team": "Ferrari",
    "Sauber": "Ferrari",
    "Alfa Romeo": "Ferrari",
    "Alfa Romeo Racing": "Ferrari",
    "Alfa Romeo F1 Team Stake": "Ferrari",
    "Kick Sauber": "Ferrari",
    "Stake F1 Team Kick Sauber": "Ferrari",

    # Mercedes
    "Mercedes": "Mercedes",
    "Mercedes-AMG PETRONAS F1 Team": "Mercedes",
    "Mercedes-AMG Petronas": "Mercedes",
    "McLaren": "Mercedes",
    "McLaren F1 Team": "Mercedes",
    "Aston Martin": "Mercedes",
    "Aston Martin Aramco F1 Team": "Mercedes",
    "Racing Point": "Mercedes",
    "Force India": "Mercedes",
    "Williams": "Mercedes",
    "Williams Racing": "Mercedes",

    # Red Bull Powertrains / Honda
    "Red Bull": "Red Bull Powertrains",
    "Red Bull Racing": "Red Bull Powertrains",
    "Oracle Red Bull Racing": "Red Bull Powertrains",
    "AlphaTauri": "Red Bull Powertrains",
    "Scuderia AlphaTauri": "Red Bull Powertrains",
    "RB": "Red Bull Powertrains",
    "Visa Cash App RB F1 Team": "Red Bull Powertrains",
    "Racing Bulls": "Red Bull Powertrains",
    "Toro Rosso": "Red Bull Powertrains",
    "Scuderia Toro Rosso": "Red Bull Powertrains",

    # Renault
    "Alpine": "Renault",
    "BWT Alpine F1 Team": "Renault",
    "Alpine F1 Team": "Renault",
    "Renault": "Renault",
    "Renault F1 Team": "Renault",
}


def get_power_unit_supplier(constructor: str) -> str:
    """Return the Power Unit manufacturer for an F1 constructor."""
    if not constructor or pd.isna(constructor):
        return "Unknown"
    c_clean = str(constructor).strip()
    if c_clean in POWER_UNIT_SUPPLIERS:
        return POWER_UNIT_SUPPLIERS[c_clean]
    c_lower = c_clean.lower()
    for key, pu in POWER_UNIT_SUPPLIERS.items():
        if key.lower() in c_lower:
            return pu
    return c_clean


@st.cache_data(show_spinner=False, ttl=3600)
def _calculate_speed_trap_metrics(sess_k: str, laps_df: pd.DataFrame) -> dict:
    """
    Extract maximum velocities recorded at SpeedST, SpeedI1, SpeedI2, and SpeedFL.
    Separates DRS-assisted vs non-DRS speed traps and aggregates metrics across
    drivers, constructors, and power unit manufacturers.
    """
    fallback = {
        "drivers_df": pd.DataFrame(),
        "constructor_summary": pd.DataFrame(),
        "power_unit_summary": pd.DataFrame(),
        "leaders": {},
        "sensors": ["SpeedST", "SpeedI1", "SpeedI2", "SpeedFL"],
        "has_data": False,
    }
    try:
        if laps_df is None or laps_df.empty:
            return fallback

        laps = laps_df.copy()
        if "Driver" not in laps.columns:
            return fallback

        sensors = ["SpeedST", "SpeedI1", "SpeedI2", "SpeedFL"]
        avail_sensors = [s for s in sensors if s in laps.columns and laps[s].dropna().any()]
        if not avail_sensors:
            return fallback

        records = []
        for drv, grp in laps.groupby("Driver"):
            team = "Unknown"
            if "Team" in grp.columns:
                teams = grp["Team"].dropna()
                if not teams.empty:
                    team = str(teams.iloc[0])

            pu = get_power_unit_supplier(team)

            rec = {
                "Driver": str(drv),
                "Team": team,
                "PowerUnit": pu,
            }

            speeds_for_max = []
            for s in sensors:
                if s in grp.columns:
                    s_vals = grp[s].dropna()
                    max_s = float(s_vals.max()) if not s_vals.empty else np.nan
                else:
                    max_s = np.nan
                rec[s] = max_s
                if pd.notna(max_s):
                    speeds_for_max.append(max_s)

            rec["OverallMax"] = max(speeds_for_max) if speeds_for_max else np.nan

            # DRS vs Non-DRS speed trap
            drs_st_max = np.nan
            non_drs_st_max = np.nan
            drs_delta = np.nan

            if "SpeedST" in grp.columns:
                if "DRS" in grp.columns:
                    drs_num = pd.to_numeric(grp["DRS"], errors="coerce")
                    drs_mask = (drs_num >= 10) | (drs_num == 1) | (grp["DRS"] == True)
                    drs_laps = grp.loc[drs_mask, "SpeedST"].dropna()
                    non_drs_laps = grp.loc[~drs_mask, "SpeedST"].dropna()
                    if not drs_laps.empty:
                        drs_st_max = float(drs_laps.max())
                    if not non_drs_laps.empty:
                        non_drs_st_max = float(non_drs_laps.max())
                    if pd.notna(drs_st_max) and pd.notna(non_drs_st_max):
                        drs_delta = drs_st_max - non_drs_st_max

            rec["SpeedST_DRS"] = drs_st_max
            rec["SpeedST_NoDRS"] = non_drs_st_max
            rec["DRS_Delta"] = drs_delta

            records.append(rec)

        if not records:
            return fallback

        drivers_df = pd.DataFrame(records)
        # Sort primarily by SpeedST descending, then by OverallMax
        sort_col = "SpeedST" if "SpeedST" in drivers_df.columns and drivers_df["SpeedST"].notna().any() else "OverallMax"
        drivers_df = drivers_df.sort_values(by=[sort_col, "OverallMax"], ascending=[False, False]).reset_index(drop=True)
        drivers_df["Pos"] = drivers_df.index + 1

        # Constructor aggregation
        cons_records = []
        for team, cgrp in drivers_df.groupby("Team"):
            pu = get_power_unit_supplier(team)
            c_rec = {
                "Team": team,
                "PowerUnit": pu,
                "DriverCount": len(cgrp),
            }
            for s in sensors:
                c_rec[f"{s}_Max"] = cgrp[s].max()
                c_rec[f"{s}_Mean"] = cgrp[s].mean()
            c_rec["OverallMax"] = cgrp["OverallMax"].max()
            cons_records.append(c_rec)

        cons_df = pd.DataFrame(cons_records)
        if not cons_df.empty:
            c_sort = "SpeedST_Max" if "SpeedST_Max" in cons_df.columns and cons_df["SpeedST_Max"].notna().any() else "OverallMax"
            cons_df = cons_df.sort_values(by=c_sort, ascending=False).reset_index(drop=True)

        # Power unit aggregation
        pu_records = []
        for pu, pugrp in drivers_df.groupby("PowerUnit"):
            pu_rec = {
                "PowerUnit": pu,
                "DriverCount": len(pugrp),
                "Teams": ", ".join(sorted(pugrp["Team"].unique())),
            }
            for s in sensors:
                pu_rec[f"{s}_Max"] = pugrp[s].max()
                pu_rec[f"{s}_Mean"] = pugrp[s].mean()
            pu_rec["OverallMax"] = pugrp["OverallMax"].max()
            pu_records.append(pu_rec)

        pu_df = pd.DataFrame(pu_records)
        if not pu_df.empty:
            pu_sort = "SpeedST_Mean" if "SpeedST_Mean" in pu_df.columns and pu_df["SpeedST_Mean"].notna().any() else "OverallMax"
            pu_df = pu_df.sort_values(by=pu_sort, ascending=False).reset_index(drop=True)

        # Leaders computation
        leaders = {}
        for s in sensors:
            valid_s = drivers_df.dropna(subset=[s])
            if not valid_s.empty:
                best_row = valid_s.loc[valid_s[s].idxmax()]
                leaders[s] = {
                    "Driver": str(best_row["Driver"]),
                    "Team": str(best_row["Team"]),
                    "Speed": float(best_row[s]),
                }
            else:
                leaders[s] = None

        valid_max = drivers_df.dropna(subset=["OverallMax"])
        if not valid_max.empty:
            best_ov = valid_max.loc[valid_max["OverallMax"].idxmax()]
            leaders["Overall"] = {
                "Driver": str(best_ov["Driver"]),
                "Team": str(best_ov["Team"]),
                "Speed": float(best_ov["OverallMax"]),
            }
        else:
            leaders["Overall"] = None

        if not pu_df.empty and "SpeedST_Mean" in pu_df.columns and pu_df["SpeedST_Mean"].notna().any():
            top_pu_row = pu_df.loc[pu_df["SpeedST_Mean"].idxmax()]
            leaders["TopPU"] = {
                "PowerUnit": str(top_pu_row["PowerUnit"]),
                "SpeedMean": float(top_pu_row["SpeedST_Mean"]),
            }
        else:
            leaders["TopPU"] = None

        valid_drs = drivers_df.dropna(subset=["DRS_Delta"])
        if not valid_drs.empty:
            best_drs = valid_drs.loc[valid_drs["DRS_Delta"].idxmax()]
            leaders["MaxDRSDelta"] = {
                "Driver": str(best_drs["Driver"]),
                "Team": str(best_drs["Team"]),
                "Delta": float(best_drs["DRS_Delta"]),
            }
        else:
            leaders["MaxDRSDelta"] = None

        return {
            "drivers_df": drivers_df,
            "constructor_summary": cons_df,
            "power_unit_summary": pu_df,
            "leaders": leaders,
            "sensors": sensors,
            "has_data": True,
        }
    except Exception:
        return fallback


# ── Intra-Team Teammate Battle & Qualifying Delta Matrix ───────────────────

@st.cache_data(show_spinner=False, ttl=3600)
def _build_teammate_battle_data(
    sess_k: str,
    laps_df: pd.DataFrame | None,
    _session_obj=None
) -> dict | None:
    """
    Extract and compute intra-team teammate head-to-head comparison analytics.
    Pairs drivers by constructor, calculating qualifying lap gaps (seconds & percentage),
    sector split advantages (S1, S2, S3), clean-air median race pace deltas, and finishing positions.
    """
    fallback = {
        "pairs": [],
        "summary": {
            "closest_battle": None,
            "largest_delta": None,
            "median_delta_s": 0.0,
            "median_delta_pct": 0.0,
            "most_dominant_driver": None,
            "total_teams": 0,
        },
        "has_data": False,
    }
    if laps_df is None or laps_df.empty:
        return fallback

    try:
        laps = laps_df.copy()
        if "Driver" not in laps.columns:
            return fallback

        # 1. Resolve Driver <-> Team mappings and results metadata
        results_df = None
        if _session_obj is not None and hasattr(_session_obj, "results") and _session_obj.results is not None and not _session_obj.results.empty:
            results_df = pd.DataFrame(_session_obj.results).copy()

        # Build driver metadata lookup
        driver_meta: dict[str, dict] = {}
        if results_df is not None and not results_df.empty:
            for _, r in results_df.iterrows():
                abbr = str(r.get("Abbreviation", "")).strip()
                num = str(r.get("DriverNumber", "")).strip()
                full_name = str(r.get("FullName", "")).strip() or abbr or num
                team = str(r.get("TeamName", "")).strip() or str(r.get("Team", "")).strip() or "Unknown"
                pos = r.get("Position", np.nan)
                grid = r.get("GridPosition", np.nan)
                
                # Check for Q1, Q2, Q3 times
                q_best_s = None
                for q_col in ["Q3", "Q2", "Q1"]:
                    if q_col in r and pd.notna(r[q_col]):
                        try:
                            val = r[q_col]
                            if hasattr(val, "total_seconds"):
                                q_sec = val.total_seconds()
                            else:
                                q_sec = pd.to_timedelta(val).total_seconds()
                            if q_sec and q_sec > 0:
                                q_best_s = q_sec
                                break
                        except Exception:
                            pass

                entry = {
                    "abbr": abbr,
                    "number": num,
                    "name": full_name,
                    "team": team,
                    "pos": int(pos) if pd.notna(pos) else None,
                    "grid": int(grid) if pd.notna(grid) else None,
                    "q_best_s": q_best_s,
                }
                if abbr:
                    driver_meta[abbr] = entry
                if num:
                    driver_meta[num] = entry

        # Group laps by Team and Driver
        if "Team" not in laps.columns and results_df is not None:
            # Map Team from results into laps
            team_map = {}
            for k, v in driver_meta.items():
                if v.get("team"):
                    team_map[k] = v["team"]
            laps["Team"] = laps["Driver"].astype(str).map(team_map).fillna("Unknown")
        elif "Team" not in laps.columns:
            laps["Team"] = "Unknown"

        # Unique teams (excluding Unknown / empty)
        teams = [t for t in laps["Team"].dropna().unique() if t and t != "Unknown"]
        if not teams and results_df is not None:
            teams = [t for t in results_df["TeamName"].dropna().unique() if t and t != "Unknown"]

        if not teams:
            return fallback

        # Helper to convert timedelta to float seconds
        def _to_sec(td) -> float | None:
            if td is None or pd.isna(td):
                return None
            try:
                if hasattr(td, "total_seconds"):
                    s = float(td.total_seconds())
                else:
                    s = float(pd.to_timedelta(td).total_seconds())
                return s if s > 0 else None
            except Exception:
                return None

        # Pre-calculate per-driver lap & sector stats
        laps["LapTime_s"] = laps["LapTime"].apply(_to_sec)
        laps["S1_s"] = laps["Sector1Time"].apply(_to_sec) if "Sector1Time" in laps.columns else None
        laps["S2_s"] = laps["Sector2Time"].apply(_to_sec) if "Sector2Time" in laps.columns else None
        laps["S3_s"] = laps["Sector3Time"].apply(_to_sec) if "Sector3Time" in laps.columns else None

        driver_stats: dict[str, dict] = {}
        for drv, grp in laps.groupby("Driver"):
            drv_str = str(drv)
            valid_laps = grp.dropna(subset=["LapTime_s"])
            best_lap = float(valid_laps["LapTime_s"].min()) if not valid_laps.empty else None
            best_s1 = float(grp["S1_s"].dropna().min()) if "S1_s" in grp and not grp["S1_s"].dropna().empty else None
            best_s2 = float(grp["S2_s"].dropna().min()) if "S2_s" in grp and not grp["S2_s"].dropna().empty else None
            best_s3 = float(grp["S3_s"].dropna().min()) if "S3_s" in grp and not grp["S3_s"].dropna().empty else None

            # Clean flyer laps for race pace
            clean_laps = grp.copy()
            if "PitInTime" in clean_laps.columns:
                clean_laps = clean_laps[clean_laps["PitInTime"].isna()]
            if "PitOutTime" in clean_laps.columns:
                clean_laps = clean_laps[clean_laps["PitOutTime"].isna()]
            if "TrackStatus" in clean_laps.columns:
                clean_laps = clean_laps[~clean_laps["TrackStatus"].astype(str).str.contains("4|5|6|7", regex=True)]

            clean_laps = clean_laps.dropna(subset=["LapTime_s"])
            if not clean_laps.empty:
                med_t = clean_laps["LapTime_s"].median()
                clean_laps = clean_laps[clean_laps["LapTime_s"] <= med_t * 1.25]

            med_race_pace = float(clean_laps["LapTime_s"].median()) if not clean_laps.empty else None

            driver_stats[drv_str] = {
                "best_lap_s": best_lap,
                "best_s1": best_s1,
                "best_s2": best_s2,
                "best_s3": best_s3,
                "median_race_pace": med_race_pace,
                "clean_laps_count": len(clean_laps),
                "total_laps": len(grp),
            }

        pairs = []
        valid_deltas_s = []
        valid_deltas_pct = []

        for team in sorted(teams):
            team_laps = laps[laps["Team"] == team]
            team_drvs = team_laps["Driver"].astype(str).unique().tolist()

            # Also check results for drivers from this team
            if results_df is not None and not results_df.empty:
                t_col = "TeamName" if "TeamName" in results_df.columns else "Team"
                r_drvs = results_df[results_df[t_col] == team]
                for _, r_row in r_drvs.iterrows():
                    cand = str(r_row.get("Abbreviation", "")).strip() or str(r_row.get("DriverNumber", "")).strip()
                    if cand and cand not in team_drvs:
                        team_drvs.append(cand)

            if len(team_drvs) < 2:
                continue

            # If more than 2 drivers, select top 2 by classification or laps count
            if len(team_drvs) > 2:
                def _drv_rank(d: str) -> tuple[int, int]:
                    """Sort key: best classified position first, then most laps completed."""
                    meta = driver_meta.get(d, {})
                    pos = meta.get("pos") if meta.get("pos") is not None else 99
                    st = driver_stats.get(d, {})
                    l_count = st.get("total_laps", 0)
                    return (pos, -l_count)

                team_drvs = sorted(team_drvs, key=_drv_rank)[:2]

            d_a, d_b = team_drvs[0], team_drvs[1]
            st_a = driver_stats.get(d_a, {})
            st_b = driver_stats.get(d_b, {})
            meta_a = driver_meta.get(d_a, {})
            meta_b = driver_meta.get(d_b, {})

            # Determine best qualifying lap (favor Q results if available, else best flyer)
            q_a = meta_a.get("q_best_s") or st_a.get("best_lap_s")
            q_b = meta_b.get("q_best_s") or st_b.get("best_lap_s")

            # Determine who is driver 1 (the faster/higher-ranked driver)
            # Default to d_a as driver 1 unless d_b is demonstrably faster
            invert = False
            if q_a is not None and q_b is not None:
                if q_b < q_a:
                    invert = True
            elif meta_a.get("pos") is not None and meta_b.get("pos") is not None:
                if meta_b["pos"] < meta_a["pos"]:
                    invert = True
            elif st_a.get("best_lap_s") is not None and st_b.get("best_lap_s") is not None:
                if st_b["best_lap_s"] < st_a["best_lap_s"]:
                    invert = True

            if invert:
                d1, d2 = d_b, d_a
                st1, st2 = st_b, st_a
                meta1, meta2 = meta_b, meta_a
                q1, q2 = q_b, q_a
            else:
                d1, d2 = d_a, d_b
                st1, st2 = st_a, st_b
                meta1, meta2 = meta_a, meta_b
                q1, q2 = q_a, q_b

            # Compute deltas
            qual_delta_s = None
            qual_delta_pct = None
            if q1 is not None and q2 is not None:
                qual_delta_s = round(float(q2 - q1), 3)
                if q1 > 0:
                    qual_delta_pct = round(float((qual_delta_s / q1) * 100.0), 2)
                valid_deltas_s.append(abs(qual_delta_s))
                if qual_delta_pct is not None:
                    valid_deltas_pct.append(abs(qual_delta_pct))

            # Sector comparison
            s1_1, s1_2 = st1.get("best_s1"), st2.get("best_s1")
            s2_1, s2_2 = st1.get("best_s2"), st2.get("best_s2")
            s3_1, s3_2 = st1.get("best_s3"), st2.get("best_s3")

            def _comp_s(val1, val2) -> tuple[str, float | None]:
                """Who was faster in a sector and by how much: (driver or "TIE", gap in s); 1 ms counts as a tie."""
                if val1 is None or val2 is None:
                    return ("TIE", None)
                diff = round(val2 - val1, 3)
                if diff > 0.001:
                    return (d1, diff)
                elif diff < -0.001:
                    return (d2, abs(diff))
                return ("TIE", 0.0)

            s1_adv, s1_delta = _comp_s(s1_1, s1_2)
            s2_adv, s2_delta = _comp_s(s2_1, s2_2)
            s3_adv, s3_delta = _comp_s(s3_1, s3_2)

            # Dominance tally
            d1_sector_wins = sum(1 for adv in [s1_adv, s2_adv, s3_adv] if adv == d1)
            d2_sector_wins = sum(1 for adv in [s1_adv, s2_adv, s3_adv] if adv == d2)

            # Race pace delta
            p1 = st1.get("median_race_pace")
            p2 = st2.get("median_race_pace")
            race_pace_delta_s = None
            if p1 is not None and p2 is not None:
                race_pace_delta_s = round(float(p2 - p1), 3)

            # Pos delta
            pos1 = meta1.get("pos")
            pos2 = meta2.get("pos")
            pos_delta = (pos2 - pos1) if (pos1 is not None and pos2 is not None) else None

            # Team colour
            t_colour = get_constructor_colour(team) or "#00E5FF"

            def _fmt_lap(s: float | None) -> str:
                if s is None or pd.isna(s):
                    return "—"
                m = int(s // 60)
                sec = s % 60
                return f"{m}:{sec:06.3f}" if m > 0 else f"{sec:.3f}s"

            pairs.append({
                "team": team,
                "team_colour": t_colour,
                "driver1": {
                    "code": d1,
                    "name": meta1.get("name", d1),
                    "pos": pos1,
                    "grid": meta1.get("grid"),
                    "best_lap_s": q1,
                    "best_lap_str": _fmt_lap(q1),
                    "s1": s1_1,
                    "s2": s2_1,
                    "s3": s3_1,
                    "median_race_pace": p1,
                    "median_race_pace_str": _fmt_lap(p1),
                    "clean_laps_count": st1.get("clean_laps_count", 0),
                },
                "driver2": {
                    "code": d2,
                    "name": meta2.get("name", d2),
                    "pos": pos2,
                    "grid": meta2.get("grid"),
                    "best_lap_s": q2,
                    "best_lap_str": _fmt_lap(q2),
                    "s1": s1_2,
                    "s2": s2_2,
                    "s3": s3_3 if (s3_3 := st2.get("best_s3")) is not None else None,
                    "median_race_pace": p2,
                    "median_race_pace_str": _fmt_lap(p2),
                    "clean_laps_count": st2.get("clean_laps_count", 0),
                },
                "faster_driver": d1,
                "trailing_driver": d2,
                "qual_delta_s": qual_delta_s,
                "qual_delta_pct": qual_delta_pct,
                "s1_advantage": s1_adv,
                "s1_delta": s1_delta,
                "s2_advantage": s2_adv,
                "s2_delta": s2_delta,
                "s3_advantage": s3_adv,
                "s3_delta": s3_delta,
                "d1_sector_wins": d1_sector_wins,
                "d2_sector_wins": d2_sector_wins,
                "sector_dominance": f"{d1} ({d1_sector_wins}–{d2_sector_wins})",
                "race_pace_delta_s": race_pace_delta_s,
                "pos_delta": pos_delta,
                "has_race_data": bool(p1 is not None and p2 is not None),
                "has_qual_data": bool(qual_delta_s is not None),
            })

        if not pairs:
            return fallback

        # Sort pairs by constructor ranking or delta
        pairs.sort(key=lambda p: (
            p["driver1"]["pos"] if p["driver1"]["pos"] is not None else 99,
            p["qual_delta_s"] if p["qual_delta_s"] is not None else 99
        ))

        # Grid summary calculations
        closest_battle = None
        largest_delta = None

        pairs_with_qual = [p for p in pairs if p["qual_delta_s"] is not None]
        if pairs_with_qual:
            closest_battle = min(pairs_with_qual, key=lambda p: abs(p["qual_delta_s"]))
            largest_delta = max(pairs_with_qual, key=lambda p: abs(p["qual_delta_s"]))

        # Most dominant driver (most sector wins & largest delta)
        most_dominant = None
        if pairs_with_qual:
            most_dominant = max(pairs_with_qual, key=lambda p: (p["d1_sector_wins"], p["qual_delta_s"] or 0))

        median_delta_s = round(float(np.median(valid_deltas_s)), 3) if valid_deltas_s else 0.0
        median_delta_pct = round(float(np.median(valid_deltas_pct)), 2) if valid_deltas_pct else 0.0

        return {
            "pairs": pairs,
            "summary": {
                "closest_battle": closest_battle,
                "largest_delta": largest_delta,
                "median_delta_s": median_delta_s,
                "median_delta_pct": median_delta_pct,
                "most_dominant_driver": most_dominant,
                "total_teams": len(pairs),
            },
            "has_data": True,
        }
    except Exception:
        return fallback


# ── Pit Lane Transit Loss & In-Lap / Out-Lap Performance Breakdown ────────────

# ── Review notes (#189): pit stop leaderboard data contract ───────────────────
# Merged from the former code_review_issue_189.md (PR #191). The full-field leaderboard failed
# to render, crashed on driver selection changes, or showed incomplete data. Data-layer fixes:
#  - driver_meta maps BOTH abbreviation and car number to the session-results row, and
#    driver_stops is keyed under both, so UI matching works whichever identifier the caller has.
#  - Stops are sorted NaN-safely on (net_loss, pit_lane_time, in_lap) and every stop gets a
#    sequential s["rank"]; driver_meta is part of the returned payload.
#  - Cache hygiene (also fixed earlier, see #177 notes in app.py): laps arrive as a plain
#    DataFrame (_all_laps1) and the session as _sess_obj, so Streamlit never hashes
#    fastf1.core.Laps / Session objects.
@st.cache_data(show_spinner=False, ttl=3600)
def _build_pit_transit_data(
    sess_k: str,
    laps_df: pd.DataFrame,
    _sess_obj=None,
    driver: str | None = None,
    **kwargs
) -> dict:
    """Decompose pit lane time loss into in-lap, pit lane transit, and out-lap warm-up.

    Evaluates the complete pit cycle:
    - Clean-air racing pace baseline: Median of valid flying laps (no pit in/out,
      accurate laps, green flag status, <= 107% median pace).
    - In-lap delta: Delta between in-lap time and racing baseline (entry deceleration & pit approach).
    - Pit lane transit duration: Timestamp difference between PitOutTime and PitInTime.
    - Out-lap delta: Delta between out-lap time and racing baseline (pit exit acceleration & cold tyre warm-up).
    - Net Total Pit Loss: Total time surrendered relative to 2 racing laps:
      ``TotalPitDelta = (t_in + t_out) - 2 * t_baseline``.
    - Sector warm-up breakdown: S1, S2, S3 deltas on the out-lap vs clean sector baselines.

    Parameters
    ----------
    sess_k : str
        Session cache key (e.g. "2024_British Grand Prix_R").
    laps_df : pd.DataFrame
        Session laps DataFrame.
    _sess_obj : fastf1.core.Session, optional
        Official session object containing results and team metadata (prefixed with _ to bypass Streamlit hashing).
    driver : str, optional
        Specific driver filter, or None for grid-wide evaluation.

    Returns
    -------
    dict
        Structured dictionary containing all pit stops, driver stops map,
        summary KPIs, and status flags.
    """
    if _sess_obj is None and "sess_obj" in kwargs:
        _sess_obj = kwargs["sess_obj"]

    fallback = {
        "all_stops": [],
        "driver_stops": {},
        "summary": {
            "fastest_pit_lane": None,
            "best_in_lap": None,
            "best_out_lap": None,
            "lowest_net_pit_loss": None,
            "grid_median_pit_loss": None,
            "grid_median_pit_lane": None,
            "total_stops": 0,
        },
        "has_data": False,
    }

    if laps_df is None or laps_df.empty:
        return fallback

    def _to_sec(val) -> float | None:
        if val is None or pd.isna(val):
            return None
        if hasattr(val, "total_seconds"):
            try:
                return round(float(val.total_seconds()), 3)
            except Exception:
                pass
        try:
            f = float(val)
            return round(f, 3) if not np.isnan(f) else None
        except Exception:
            return None

    try:
        df = laps_df.copy()

        # Build driver and constructor metadata lookup (mapping both abbreviation and driver number)
        driver_meta = {}
        if _sess_obj is not None and hasattr(_sess_obj, "results") and _sess_obj.results is not None:
            for _, r in _sess_obj.results.iterrows():
                abbr = str(r.get("Abbreviation") or "").strip()
                num = str(r.get("DriverNumber") or "").strip()
                bcast = str(r.get("BroadcastName") or "").strip()
                t_name = str(r.get("TeamName") or "Unknown")
                meta_item = {
                    "team": t_name,
                    "team_colour": TEAM_COLOURS.get(t_name, "#ffffff"),
                    "full_name": str(r.get("FullName") or abbr or num or bcast),
                    "pos": int(r["Position"]) if pd.notna(r.get("Position")) else None,
                    "abbr": abbr,
                    "num": num,
                }
                if abbr:
                    driver_meta[abbr] = meta_item
                if num:
                    driver_meta[num] = meta_item
                if bcast:
                    driver_meta[bcast] = meta_item

        unique_drivers = df["Driver"].dropna().unique()

        # Phase 1: Compute baseline racing pace and sector baselines per driver
        driver_baselines = {}
        grid_lap_times = []

        for d in unique_drivers:
            d_laps = df[df["Driver"] == d].copy()
            clean = d_laps[d_laps["PitInTime"].isna() & d_laps["PitOutTime"].isna()].copy()
            if "IsAccurate" in clean.columns:
                acc = clean[clean["IsAccurate"] == True]
                if not acc.empty:
                    clean = acc
            if "TrackStatus" in clean.columns:
                clear = clean[clean["TrackStatus"].astype(str).str.contains("^[1]$", regex=True, na=True)]
                if not clear.empty:
                    clean = clear

            lap_secs = [_to_sec(t) for t in clean["LapTime"] if _to_sec(t) is not None]
            if len(lap_secs) >= 3:
                med_val = float(np.median(lap_secs))
                lap_secs = [t for t in lap_secs if t <= 1.07 * med_val]

            base_lap = round(float(np.median(lap_secs)), 3) if lap_secs else None
            if base_lap is not None:
                grid_lap_times.append(base_lap)

            # Sector baselines
            s1_secs = [_to_sec(t) for t in clean.get("Sector1Time", []) if _to_sec(t) is not None]
            s2_secs = [_to_sec(t) for t in clean.get("Sector2Time", []) if _to_sec(t) is not None]
            s3_secs = [_to_sec(t) for t in clean.get("Sector3Time", []) if _to_sec(t) is not None]

            driver_baselines[d] = {
                "base_lap_s": base_lap,
                "base_s1": round(float(np.median(s1_secs)), 3) if s1_secs else None,
                "base_s2": round(float(np.median(s2_secs)), 3) if s2_secs else None,
                "base_s3": round(float(np.median(s3_secs)), 3) if s3_secs else None,
            }

        grid_median_lap = round(float(np.median(grid_lap_times)), 3) if grid_lap_times else None

        # Phase 2: Detect pit stop sequences and evaluate losses
        all_stops = []
        driver_stops = {}

        for d in unique_drivers:
            d_laps = df[df["Driver"] == d].sort_values("LapNumber").reset_index(drop=True)
            meta = driver_meta.get(d, {})
            team_name = meta.get("team") or str(d_laps["Team"].iloc[0] if "Team" in d_laps.columns else "Unknown")
            team_col = meta.get("team_colour") or TEAM_COLOURS.get(team_name, "#ffffff")
            full_name = meta.get("full_name") or d

            base_info = driver_baselines.get(d, {})
            d_base_lap = base_info.get("base_lap_s") or grid_median_lap
            d_base_s1 = base_info.get("base_s1")
            d_base_s2 = base_info.get("base_s2")
            d_base_s3 = base_info.get("base_s3")

            d_stops = []
            stop_idx = 0
            handled_out_idx = -1

            for i in range(len(d_laps)):
                if i <= handled_out_idx:
                    continue

                row_in = d_laps.iloc[i]
                has_pit_in = pd.notna(row_in.get("PitInTime"))
                has_pit_out = pd.notna(row_in.get("PitOutTime"))

                if has_pit_in:
                    stop_idx += 1
                    in_lap_num = int(row_in["LapNumber"])
                    in_lap_time_s = _to_sec(row_in.get("LapTime"))

                    # Identify out-lap (next lap)
                    row_out = d_laps.iloc[i + 1] if i + 1 < len(d_laps) else None
                    if row_out is not None:
                        handled_out_idx = i + 1
                    out_lap_num = int(row_out["LapNumber"]) if row_out is not None else in_lap_num + 1
                    out_lap_time_s = _to_sec(row_out.get("LapTime")) if row_out is not None else None
                elif has_pit_out and i > 0:
                    # Fallback when PitInTime is missing but PitOutTime is present on out-lap
                    stop_idx += 1
                    row_out = row_in
                    row_in = d_laps.iloc[i - 1]
                    in_lap_num = int(row_in["LapNumber"])
                    in_lap_time_s = _to_sec(row_in.get("LapTime"))
                    out_lap_num = int(row_out["LapNumber"])
                    out_lap_time_s = _to_sec(row_out.get("LapTime"))
                else:
                    continue

                # Pit lane transit duration
                pit_lane_time_s = None
                if row_out is not None and pd.notna(row_out.get("PitOutTime")) and pd.notna(row_in.get("PitInTime")):
                    try:
                        dur = (row_out["PitOutTime"] - row_in["PitInTime"]).total_seconds()
                        if 3.0 <= dur <= 300.0:
                            pit_lane_time_s = round(float(dur), 3)
                    except Exception:
                        pass
                elif pd.notna(row_in.get("PitOutTime")) and pd.notna(row_in.get("PitInTime")):
                    try:
                        dur = (row_in["PitOutTime"] - row_in["PitInTime"]).total_seconds()
                        if 3.0 <= dur <= 300.0:
                            pit_lane_time_s = round(float(dur), 3)
                    except Exception:
                        pass

                # Compound transitions
                old_cmp = str(row_in.get("Compound", "?")).upper()
                new_cmp = str(row_out.get("Compound", "?")).upper() if row_out is not None else "?"

                # In-lap delta (time lost entering pit)
                in_lap_delta_s = None
                if in_lap_time_s is not None and d_base_lap is not None:
                    in_lap_delta_s = round(float(in_lap_time_s - d_base_lap), 3)

                # Out-lap delta (time lost exiting and warming cold tyres)
                out_lap_delta_s = None
                if out_lap_time_s is not None and d_base_lap is not None:
                    out_lap_delta_s = round(float(out_lap_time_s - d_base_lap), 3)

                # Net total pit loss: (t_in + t_out) - 2 * t_baseline
                net_pit_loss_s = None
                if in_lap_delta_s is not None and out_lap_delta_s is not None:
                    net_pit_loss_s = round(float(in_lap_delta_s + out_lap_delta_s), 3)
                elif pit_lane_time_s is not None:
                    # Fallback estimate: pit lane transit + estimated entry/exit delta
                    net_pit_loss_s = round(float(pit_lane_time_s + (in_lap_delta_s or 3.0)), 3)

                # Out-lap cold tyre sector breakdown
                out_s1 = _to_sec(row_out.get("Sector1Time")) if row_out is not None else None
                out_s2 = _to_sec(row_out.get("Sector2Time")) if row_out is not None else None
                out_s3 = _to_sec(row_out.get("Sector3Time")) if row_out is not None else None

                s1_warmup_s = round(float(out_s1 - d_base_s1), 3) if (out_s1 is not None and d_base_s1 is not None) else None
                s2_warmup_s = round(float(out_s2 - d_base_s2), 3) if (out_s2 is not None and d_base_s2 is not None) else None
                s3_warmup_s = round(float(out_s3 - d_base_s3), 3) if (out_s3 is not None and d_base_s3 is not None) else None

                stop_record = {
                    "driver": d,
                    "full_name": full_name,
                    "team": team_name,
                    "team_colour": team_col,
                    "team_color": team_col,
                    "stop_num": stop_idx,
                    "in_lap": in_lap_num,
                    "out_lap": out_lap_num,
                    "in_lap_time_s": in_lap_time_s,
                    "out_lap_time_s": out_lap_time_s,
                    "base_lap_s": d_base_lap,
                    "baseline_lap_s": d_base_lap,
                    "pit_lane_time_s": pit_lane_time_s,
                    "in_lap_delta_s": in_lap_delta_s,
                    "out_lap_delta_s": out_lap_delta_s,
                    "net_pit_loss_s": net_pit_loss_s,
                    "s1_warmup_s": s1_warmup_s,
                    "s2_warmup_s": s2_warmup_s,
                    "s3_warmup_s": s3_warmup_s,
                    "out_lap_s1_delta_s": s1_warmup_s,
                    "out_lap_s2_delta_s": s2_warmup_s,
                    "out_lap_s3_delta_s": s3_warmup_s,
                    "old_compound": old_cmp,
                    "new_compound": new_cmp,
                }

                d_stops.append(stop_record)
                all_stops.append(stop_record)

            if d_stops:
                driver_stops[str(d)] = d_stops
                meta = driver_meta.get(str(d), {})
                if meta.get("abbr") and meta["abbr"] != str(d):
                    driver_stops[meta["abbr"]] = d_stops
                if meta.get("num") and meta["num"] != str(d):
                    driver_stops[meta["num"]] = d_stops

        if not all_stops:
            return fallback

        # Phase 3: Compute Summary KPIs
        stops_with_pit_lane = [s for s in all_stops if s["pit_lane_time_s"] is not None]
        stops_with_in_lap = [s for s in all_stops if s["in_lap_delta_s"] is not None and s["in_lap_delta_s"] > 0]
        stops_with_out_lap = [s for s in all_stops if s["out_lap_delta_s"] is not None and s["out_lap_delta_s"] > 0]
        stops_with_net_loss = [s for s in all_stops if s["net_pit_loss_s"] is not None and s["net_pit_loss_s"] > 0]

        fastest_pit_lane = min(stops_with_pit_lane, key=lambda s: s["pit_lane_time_s"]) if stops_with_pit_lane else None
        best_in_lap = min(stops_with_in_lap, key=lambda s: s["in_lap_delta_s"]) if stops_with_in_lap else None
        best_out_lap = min(stops_with_out_lap, key=lambda s: s["out_lap_delta_s"]) if stops_with_out_lap else None
        lowest_net_pit_loss = min(stops_with_net_loss, key=lambda s: s["net_pit_loss_s"]) if stops_with_net_loss else None

        grid_median_pit_loss = round(float(np.median([s["net_pit_loss_s"] for s in stops_with_net_loss])), 3) if stops_with_net_loss else None
        grid_median_pit_lane = round(float(np.median([s["pit_lane_time_s"] for s in stops_with_pit_lane])), 3) if stops_with_pit_lane else None

        summary_fastest = {
            "driver": fastest_pit_lane["driver"],
            "lap": fastest_pit_lane["in_lap"],
            "time_s": fastest_pit_lane["pit_lane_time_s"],
            "pit_lane_time_s": fastest_pit_lane["pit_lane_time_s"],
            "team": fastest_pit_lane["team"],
            "team_color": fastest_pit_lane.get("team_colour"),
            "team_colour": fastest_pit_lane.get("team_colour"),
        } if fastest_pit_lane else None

        summary_best_in = {
            "driver": best_in_lap["driver"],
            "lap": best_in_lap["in_lap"],
            "delta_s": best_in_lap["in_lap_delta_s"],
            "in_lap_delta_s": best_in_lap["in_lap_delta_s"],
            "team": best_in_lap["team"],
            "team_color": best_in_lap.get("team_colour"),
            "team_colour": best_in_lap.get("team_colour"),
        } if best_in_lap else None

        summary_best_out = {
            "driver": best_out_lap["driver"],
            "lap": best_out_lap["out_lap"],
            "delta_s": best_out_lap["out_lap_delta_s"],
            "out_lap_delta_s": best_out_lap["out_lap_delta_s"],
            "team": best_out_lap["team"],
            "team_color": best_out_lap.get("team_colour"),
            "team_colour": best_out_lap.get("team_colour"),
        } if best_out_lap else None

        summary_lowest_loss = {
            "driver": lowest_net_pit_loss["driver"],
            "lap": lowest_net_pit_loss["in_lap"],
            "loss_s": lowest_net_pit_loss["net_pit_loss_s"],
            "net_pit_loss_s": lowest_net_pit_loss["net_pit_loss_s"],
            "team": lowest_net_pit_loss["team"],
            "team_color": lowest_net_pit_loss.get("team_colour"),
            "team_colour": lowest_net_pit_loss.get("team_colour"),
        } if lowest_net_pit_loss else None

        # Sort all stops by net pit loss (or pit lane duration if net loss missing)
        def _stop_sort_key(s):
            loss = s.get("net_pit_loss_s")
            lane = s.get("pit_lane_time_s")
            v_loss = float(loss) if (loss is not None and not pd.isna(loss)) else 9999.0
            v_lane = float(lane) if (lane is not None and not pd.isna(lane)) else 9999.0
            return (v_loss, v_lane, s.get("in_lap", 0))

        all_stops.sort(key=_stop_sort_key)
        for r_idx, s in enumerate(all_stops, start=1):
            s["rank"] = r_idx

        return {
            "all_stops": all_stops,
            "driver_stops": driver_stops,
            "driver_meta": driver_meta,
            "summary": {
                "fastest_pit_lane": summary_fastest,
                "best_in_lap": summary_best_in,
                "best_out_lap": summary_best_out,
                "lowest_net_pit_loss": summary_lowest_loss,
                "grid_median_pit_loss": grid_median_pit_loss,
                "grid_median_pit_lane": grid_median_pit_lane,
                "total_stops": len(all_stops),
            },
            "has_data": True,
        }
    except Exception:
        return fallback





# ── Weekend Multi-Session Progression Tracker (Issue #156) ────────────────────
# CHANGE (#156): everything below is new. It traces one driver across every
# session of a single Grand Prix (FP1 → FP2 → FP3 → Q / Sprint → Race).
# The work is split in three so the maths stays testable without network access:
#   1. _summarise_weekend_session   — pure: one session's laps  → one summary dict
#   2. _aggregate_weekend_progression — pure: summaries          → deltas / matrix / cards
#   3. _build_weekend_progression_data — I/O: loads the sessions, calls 1 and 2

# Review notes (#156): merged from the former code_review_issue_156.md.
#  - _build_weekend_progression_data is @st.cache_data and loads sessions laps-only; a failing
#    or empty session is listed under "skipped" instead of aborting the build.
#  - Driver filtering uses laps_df[laps_df["Driver"] == driver]; laps are cast with
#    pd.DataFrame(sess.laps.copy()); no st.session_state access inside cached functions.
#  - Verified: pytest and py_compile only. NOT verified: browser rendering or a real
#    multi-session network load.
# Short code → display label, in running order. Used to order sessions and to
# classify which ones count as "practice" or "qualifying" for the improvement card.
_WEEKEND_SESSION_LABELS: dict[str, str] = {
    "FP1": "FP1", "FP2": "FP2", "FP3": "FP3",
    "SQ": "Sprint Quali", "SS": "Sprint Shootout", "S": "Sprint",
    "Q": "Qualifying", "R": "Race",
}
# FastF1 schedule names → short codes (mirrors the map used by the sidebar in app.py).
_WEEKEND_NAME_TO_CODE: dict[str, str] = {
    "Practice 1": "FP1", "Practice 2": "FP2", "Practice 3": "FP3",
    "Sprint Qualifying": "SQ", "Sprint Shootout": "SS", "Sprint": "S",
    "Qualifying": "Q", "Race": "R",
}


def _summarise_weekend_session(code: str, laps_df: pd.DataFrame, driver: str) -> dict | None:
    """Reduce one session's laps to the figures the progression tracker needs for ``driver``.

    Returns the driver's fastest lap (with compound), lap count, top speed-trap reading,
    per-compound lap / stint usage, and the field's fastest lap for context. ``None`` if the
    driver set no laps in this session.
    """
    try:
        if laps_df is None or laps_df.empty or "Driver" not in laps_df.columns:
            return None
        drv = laps_df[laps_df["Driver"] == driver].copy()
        if drv.empty:
            return None

        # Field best, used later to express pace as a gap that is comparable across
        # sessions run in different conditions (a raw lap time is not).
        field_times = laps_df["LapTime"].dropna() if "LapTime" in laps_df.columns else pd.Series(dtype="timedelta64[ns]")
        field_best_s = float(field_times.dt.total_seconds().min()) if not field_times.empty else None

        timed = drv.dropna(subset=["LapTime"]) if "LapTime" in drv.columns else drv.iloc[0:0]
        fastest_s = fastest_cmp = fastest_lap_no = None
        if not timed.empty:
            best = timed.loc[timed["LapTime"].idxmin()]
            fastest_s = float(best["LapTime"].total_seconds())
            fastest_cmp = str(best["Compound"]).upper() if "Compound" in best and pd.notna(best["Compound"]) else "UNKNOWN"
            fastest_lap_no = int(best["LapNumber"]) if "LapNumber" in best and pd.notna(best["LapNumber"]) else None

        top_speed = None
        if "SpeedST" in drv.columns and drv["SpeedST"].notna().any():
            top_speed = float(drv["SpeedST"].max())

        # Tyre usage: laps run on each compound, and how many distinct stints used it.
        compounds: dict[str, dict] = {}
        if "Compound" in drv.columns:
            for cmp, grp in drv.dropna(subset=["Compound"]).groupby("Compound"):
                stints = grp["Stint"].nunique() if "Stint" in grp.columns else 1
                compounds[str(cmp).upper()] = {"laps": int(len(grp)), "stints": int(stints)}

        return {
            "code": code,
            "label": _WEEKEND_SESSION_LABELS.get(code, code),
            "fastest_s": fastest_s,
            "fastest_compound": fastest_cmp,
            "fastest_lap_no": fastest_lap_no,
            "field_best_s": field_best_s,
            "gap_to_field_s": (fastest_s - field_best_s) if fastest_s is not None and field_best_s is not None else None,
            "lap_count": int(len(drv)),
            "top_speed": top_speed,
            "compounds": compounds,
        }
    except Exception:
        return None


def _aggregate_weekend_progression(summaries: list[dict], circuit_length_km: float | None = None) -> dict | None:
    """Combine per-session summaries into deltas, a tyre matrix and headline cards.

    Computes: session-to-session fastest-lap delta (negative = quicker), total mileage
    (laps, and km when ``circuit_length_km`` is known), a compound × session lap matrix,
    and the best-practice → best-qualifying pace improvement.
    """
    if not summaries:
        return None

    order = list(_WEEKEND_SESSION_LABELS)
    sessions = sorted(summaries, key=lambda s: order.index(s["code"]) if s["code"] in order else 99)

    # Delta vs the previous session that produced a lap time (a step chart consumes this).
    prev = None
    for s in sessions:
        cur = s.get("fastest_s")
        s["delta_prev_s"] = (cur - prev) if cur is not None and prev is not None else None
        if cur is not None:
            prev = cur

    total_laps = sum(s["lap_count"] for s in sessions)

    # Tyre allocation matrix: {compound: {session_code: laps}}.
    matrix: dict[str, dict[str, int]] = {}
    for s in sessions:
        for cmp, info in s["compounds"].items():
            matrix.setdefault(cmp, {})[s["code"]] = info["laps"]

    # Practice → Qualifying: best practice lap against the qualifying lap. Sprint
    # qualifying is only used when the weekend has no standard "Q" lap.
    practice = [s for s in sessions if s["code"].startswith("FP") and s["fastest_s"] is not None]
    quali = next((s for s in sessions if s["code"] == "Q" and s["fastest_s"] is not None), None) \
        or next((s for s in sessions if s["code"] in ("SQ", "SS") and s["fastest_s"] is not None), None)
    improvement = None
    if practice and quali:
        best_fp = min(practice, key=lambda s: s["fastest_s"])
        d = quali["fastest_s"] - best_fp["fastest_s"]
        improvement = {
            "from_label": best_fp["label"], "to_label": quali["label"],
            "from_s": best_fp["fastest_s"], "to_s": quali["fastest_s"],
            "delta_s": d, "delta_pct": d / best_fp["fastest_s"] * 100.0,
            # Gap-to-field change strips out track evolution: positive = closed on the field.
            "field_gap_change_s": (
                best_fp["gap_to_field_s"] - quali["gap_to_field_s"]
                if best_fp.get("gap_to_field_s") is not None and quali.get("gap_to_field_s") is not None else None
            ),
        }

    speeds = [s["top_speed"] for s in sessions if s["top_speed"] is not None]
    return {
        "sessions": sessions,
        "total_laps": total_laps,
        "total_km": round(total_laps * circuit_length_km, 1) if circuit_length_km else None,
        "tyre_matrix": matrix,
        "improvement": improvement,
        "max_top_speed": max(speeds) if speeds else None,
    }


@st.cache_data(show_spinner=False, ttl=3600)
def _build_weekend_progression_data(
    year: int,
    gp: str,
    driver: str,
    circuit_length_km: float | None = None,
) -> dict | None:
    """Load every completed session of a Grand Prix and trace ``driver`` across them.

    Sessions are loaded laps-only (no telemetry) so the batch stays fast; sessions that are
    not yet available are listed under ``skipped`` rather than failing the whole build.
    Supports both FastF1 and the free no-sign-in OpenF1/Jolpica fallback.
    """
    event = None
    used_schedule_fallback = False
    try:
        event = fastf1.get_event(year, gp)
    except Exception:
        try:
            sched = load_schedule(year)
            m = sched[sched["EventName"] == gp]
            if not m.empty:
                event = m.iloc[0]
                used_schedule_fallback = True
        except Exception:
            return None
    if event is None:
        return None

    summaries: list[dict] = []
    skipped: list[str] = []
    for i in range(1, 6):
        name = event.get(f"Session{i}")
        if name is None or pd.isna(name) or not str(name).strip():
            continue
        code = _WEEKEND_NAME_TO_CODE.get(str(name).strip())
        if code is None:
            continue
        laps = None
        if not used_schedule_fallback:
            try:
                sess = fastf1.get_session(year, gp, code)
                sess.load(telemetry=False, laps=True, weather=False, messages=False)
                if hasattr(sess, "laps") and sess.laps is not None and not sess.laps.empty:
                    laps = pd.DataFrame(sess.laps.copy())
            except Exception:
                laps = None

        # Free no-sign-in fallback (OpenF1 / Jolpica) when FastF1 live-timing rejects unauthenticated requests
        if laps is None or laps.empty:
            try:
                if int(year) >= 2023:
                    free_s = _load_openf1_session(year, gp, code, event_row=event, load_extras=False)
                    if free_s is not None and not free_s.laps.empty:
                        laps = pd.DataFrame(free_s.laps.copy())
            except Exception:
                laps = None

        if laps is None or laps.empty:
            skipped.append(_WEEKEND_SESSION_LABELS.get(code, code))
            continue

        summary = _summarise_weekend_session(code, laps, driver)
        if summary is None:
            skipped.append(_WEEKEND_SESSION_LABELS.get(code, code))
        else:
            summaries.append(summary)

    result = _aggregate_weekend_progression(summaries, circuit_length_km)
    if result is not None:
        result["skipped"] = skipped
    return result


# ── Clean Air vs Dirty Air Pace Impact & Overtaking Analysis (Issue #157) ─────
# CHANGE (#157): everything below is new. For each race lap it works out the gap to
# the car ahead, files the lap into a traffic zone, and measures how much slower
# the driver was when following than when running free.
# Split in two so the maths is testable without FastF1:
#   _classify_traffic_zone   — pure: gap (s) → zone name
#   _build_dirty_air_analysis — cached: laps DataFrame → per-driver results

# Review notes (#157): merged from the former code_review_issue_157.md.
#  - Zone thresholds are module constants and their boundaries are tested (2.5 s and 0.8 s
#    both count as Dirty Air). Only the car exactly one position ahead gives a gap; the
#    leader, or a gap across a missing record, is NaN and treated as clean air.
#  - A failing test exposed a real bias: fitting the fuel/tyre trend on ALL laps absorbed the
#    traffic effect (traffic clusters early or late). The slope is fitted on clean-air laps only.
#  - Deviation from the issue text: deficit is dirty - clean (positive = slower).
#  - Known limitation: an overtake caused by the car ahead pitting or retiring is not
#    filtered out, so the success rate can read slightly high.
#  - NOT verified: browser rendering and results on real FastF1 race data.
# Zone thresholds (seconds to the car ahead), as specified in the issue.
CLEAN_AIR_GAP_S = 2.5   # above this: clean air
BATTLE_GAP_S = 0.8      # below this: within DRS range / battle zone
_ZONE_CLEAN, _ZONE_DIRTY, _ZONE_BATTLE = "Clean Air", "Dirty Air", "DRS / Battle"


def _classify_traffic_zone(gap_s: float | None) -> str:
    """Map the gap to the car ahead (seconds) to Clean Air, Dirty Air or DRS / Battle.

    ``None`` / NaN means there is no car ahead (race leader), which is clean air.
    """
    if gap_s is None or pd.isna(gap_s) or gap_s > CLEAN_AIR_GAP_S:
        return _ZONE_CLEAN
    return _ZONE_BATTLE if gap_s < BATTLE_GAP_S else _ZONE_DIRTY


def _lap_gaps_to_car_ahead(laps: pd.DataFrame) -> pd.Series:
    """Gap (s) to the car one position ahead at the end of every lap, indexed like ``laps``.

    Uses the session clock at lap completion (``Time``) so missing lap times do not
    accumulate error. The gap is NaN for the leader or when the car ahead has no
    record for that lap (we only trust the car *immediately* ahead).
    """
    d = laps[["Driver", "LapNumber", "Position", "Time"]].dropna().copy()
    d["t"] = d["Time"].dt.total_seconds()
    gaps = pd.Series(np.nan, index=laps.index, dtype=float)
    for _, grp in d.groupby("LapNumber"):
        g = grp.sort_values("Position")
        contiguous = g["Position"].diff() == 1  # car ahead must be exactly P-1
        gaps.loc[g.index] = np.where(contiguous, g["t"].diff(), np.nan)
    return gaps


@st.cache_data(show_spinner=False, ttl=3600)
def _build_dirty_air_analysis(
    sess_k: str,
    laps_df: pd.DataFrame,
    drivers: list[str] | None = None,
) -> dict | None:
    """Quantify the pace lost following other cars and the overtakes made from within DRS range.

    Per driver returns: clean-air share of the race, dirty-air pace deficit
    (``median(dirty) - median(clean)``, positive = slower), total time lost in traffic,
    and an overtaking success rate. Lap times are detrended against lap number (fuel burn
    and tyre wear, slope fitted on clean-air laps only) before the medians are compared,
    so late-race clean laps are not flattered. Only green-flag, accurate, non-pit laps within 107% of the driver's median
    enter the pace comparison.
    """
    try:
        needed = {"Driver", "LapNumber", "LapTime", "Position", "Time"}
        if laps_df is None or laps_df.empty or not needed.issubset(laps_df.columns):
            return None

        laps = laps_df.copy()
        laps["Gap"] = _lap_gaps_to_car_ahead(laps)
        # Traffic during a lap is better approximated by the gap at its start *and* end.
        laps = laps.sort_values(["Driver", "LapNumber"])
        laps["GapStart"] = laps.groupby("Driver")["Gap"].shift(1)
        laps["GapUsed"] = laps[["GapStart", "Gap"]].mean(axis=1, skipna=True)
        laps["Zone"] = laps["GapUsed"].map(_classify_traffic_zone)

        pit = pd.Series(False, index=laps.index)
        for col in ("PitInTime", "PitOutTime"):
            if col in laps.columns:
                pit |= laps[col].notna()
        laps["IsPit"] = pit

        wanted = drivers or sorted(laps["Driver"].dropna().unique())
        out: dict[str, dict] = {}
        for drv in wanted:
            d = laps[laps["Driver"] == drv].dropna(subset=["LapTime", "LapNumber"]).copy()
            if d.empty:
                continue
            d["t"] = d["LapTime"].dt.total_seconds()

            # Pace-eligible laps: green flag, accurate, not a pit lap.
            ok = ~d["IsPit"]
            if "IsAccurate" in d.columns:
                ok &= d["IsAccurate"] == True  # noqa: E712 (NaN-safe comparison)
            if "TrackStatus" in d.columns:
                ok &= ~d["TrackStatus"].astype(str).str.contains("4|5|6|7")
            d = d[ok]
            if len(d) < 5:
                continue
            d = d[d["t"] <= d["t"].median() * 1.07].copy()
            if len(d) < 5:
                continue

            # Remove the fuel / tyre trend so zones are compared on equal footing. The
            # slope is fitted on CLEAN-air laps only: traffic is often concentrated early
            # or late in a race, so fitting all laps would soak up the very traffic effect
            # being measured. With too few clean laps no trend is removed (slope 0).
            clean_fit = d[d["Zone"] == _ZONE_CLEAN]
            slope = 0.0
            if len(clean_fit) >= 5 and clean_fit["LapNumber"].nunique() >= 3:
                slope = float(np.polyfit(clean_fit["LapNumber"], clean_fit["t"], 1)[0])
            d["adj"] = d["t"] - slope * (d["LapNumber"] - d["LapNumber"].mean())

            clean = d[d["Zone"] == _ZONE_CLEAN]
            dirty = d[d["Zone"] == _ZONE_DIRTY]
            battle = d[d["Zone"] == _ZONE_BATTLE]
            clean_med = float(clean["adj"].median()) if not clean.empty else None
            dirty_med = float(dirty["adj"].median()) if not dirty.empty else None
            battle_med = float(battle["adj"].median()) if not battle.empty else None

            followed = pd.concat([dirty, battle])
            time_lost = float((followed["adj"] - clean_med).sum()) if clean_med is not None and not followed.empty else None

            # Overtakes: runs of consecutive laps spent within battle range; a run
            # succeeds if the driver gained a place (not via their own pit stop) during it.
            full = laps[laps["Driver"] == drv].sort_values("LapNumber").copy()
            full["PosGain"] = (full["Position"].shift(1) - full["Position"]) > 0
            full["PosGain"] &= ~(full["IsPit"] | full["IsPit"].shift(1, fill_value=False))
            in_battle = (full["Zone"] == _ZONE_BATTLE) & full["GapStart"].notna()
            run_id = (in_battle != in_battle.shift(fill_value=False)).cumsum()[in_battle]
            attempts = successes = 0
            for _, run in full[in_battle].groupby(run_id):
                attempts += 1
                # Include the lap after the run ends: the pass often completes on the line.
                last = run["LapNumber"].max()
                window = full[(full["LapNumber"] >= run["LapNumber"].min()) & (full["LapNumber"] <= last + 1)]
                successes += int(window["PosGain"].any())

            out[str(drv)] = {
                "laps": d[["LapNumber", "t", "adj", "Zone", "GapUsed"]].reset_index(drop=True),
                "zone_counts": {z: int((d["Zone"] == z).sum()) for z in (_ZONE_CLEAN, _ZONE_DIRTY, _ZONE_BATTLE)},
                "clean_pct": float((d["Zone"] == _ZONE_CLEAN).mean() * 100.0),
                "clean_median_s": clean_med,
                "dirty_median_s": dirty_med,
                "battle_median_s": battle_med,
                "dirty_deficit_s": (dirty_med - clean_med) if clean_med is not None and dirty_med is not None else None,
                "battle_deficit_s": (battle_med - clean_med) if clean_med is not None and battle_med is not None else None,
                "time_lost_s": time_lost,
                "overtake_attempts": attempts,
                "overtakes": successes,
                "overtake_rate_pct": (successes / attempts * 100.0) if attempts else None,
            }
        return {"drivers": out} if out else None
    except Exception:
        return None


# ── Automated Session Brag Video: Telemetry Latent Space (Issue #171) ─────────
# CHANGE (#171): everything below is new. A lap's multi-channel telemetry is standardised
# and projected onto its top principal components (a PCA "latent manifold" z(t)), highlight
# moments are detected on it, and a cubic spline turns it into a smooth per-frame trajectory
# for the video renderer in src/charts/video.py.
#   _build_telemetry_latent_manifold — cached: telemetry DataFrame → latent dict (or None)
#   _extract_brag_worthy_moments     — pure: latent dict + laps → highlight moments
#   _interpolate_latent_trajectory   — pure: latent dict → (n_frames, k) spline array
# PCA is done with numpy SVD, so no scikit-learn dependency is added.

# Review notes (#171): kept here instead of a separate review file.
#  - No scikit-learn: PCA is numpy SVD on standardised channels (constant channels get std 1
#    so they cannot divide by zero); only channels present in the telemetry are used (>= 3).
#  - Lateral G is v² · curvature from X/Y (FastF1 units are 1/10 m); without position data
#    a_lat is 0 and the renderer draws a progress line instead of a circuit.
#  - A failing test showed the first apex detector (a +/-5-sample window) never fired on
#    shallow corners; it is now scipy find_peaks on -speed with 20 km/h prominence.
#  - Deviations from the issue text: _build_telemetry_latent_manifold takes the lap's telemetry
#    DataFrame (laps_df cannot supply it); generate_brag_video_frames returns (bytes, mime)
#    because the encoder may fall back from MP4 to GIF.
#  - Verified: pytest (16 tests, incl. GIF fallback and MP4-failure fallback) and a visual check
#    of a rendered frame. NOT verified: the imageio MP4 path (ffmpeg is not installed here),
#    real FastF1 telemetry, and in-browser playback.
#  - Cost: pure-Pillow frames run ~2-3 ms per 360p frame; MAX_FRAMES / GIF_MAX_FRAMES and the
#    playback-speed control keep a request bounded.
# Latent channels fed to PCA (those missing from the telemetry are skipped, not faked).
_LATENT_CHANNELS = ["Speed", "Throttle", "Brake", "RPM", "Gear", "DRS", "a_lon", "a_lat"]


def _smooth(x: np.ndarray, window: int = 5) -> np.ndarray:
    """Centred moving average that keeps the array length (edges use a shrinking window)."""
    if window <= 1 or len(x) < window:
        return x
    k = np.ones(window) / window
    pad = window // 2
    padded = np.pad(x, (pad, window - 1 - pad), mode="edge")
    return np.convolve(padded, k, mode="valid")


@st.cache_data(show_spinner=False, ttl=3600)
def _build_telemetry_latent_manifold(
    sess_k: str,
    driver: str,
    lap_num: int,
    tel_df: pd.DataFrame,
    k: int = 3,
) -> dict | None:
    """Standardise a lap's telemetry channels and project them onto a k-dim PCA latent manifold.

    Returns the latent trajectory ``z`` (n × k), explained-variance ratios, the derived
    longitudinal / lateral acceleration (G) and the raw channels the renderer needs; ``None``
    when the telemetry is too incomplete (no Speed/Distance/Time or fewer than 20 samples).
    """
    try:
        if tel_df is None or tel_df.empty or not {"Speed", "Distance", "Time"}.issubset(tel_df.columns):
            return None
        df = tel_df.sort_values("Distance").dropna(subset=["Speed", "Distance", "Time"]).copy()
        df = df.drop_duplicates(subset="Time")
        if len(df) < 20:
            return None

        t = df["Time"].dt.total_seconds().to_numpy(dtype=float)
        t = t - t[0]
        v_ms = df["Speed"].to_numpy(dtype=float) / 3.6
        dt = np.maximum(np.gradient(t), 1e-3)
        # Longitudinal G from the speed derivative (negative = braking), lightly smoothed.
        a_lon = _smooth(np.gradient(v_ms) / dt / 9.81, 5)

        # Lateral G from path curvature: a_lat = v² · κ. FastF1 X/Y are in 1/10 m.
        a_lat = np.zeros(len(df))
        has_xy = {"X", "Y"}.issubset(df.columns) and df[["X", "Y"]].notna().all().all()
        if has_xy:
            x = _smooth(df["X"].to_numpy(dtype=float) / 10.0, 5)
            y = _smooth(df["Y"].to_numpy(dtype=float) / 10.0, 5)
            heading = np.unwrap(np.arctan2(np.gradient(y), np.gradient(x)))
            ds = np.maximum(np.gradient(df["Distance"].to_numpy(dtype=float)), 1e-3)
            a_lat = _smooth(v_ms ** 2 * np.gradient(heading) / ds / 9.81, 5)

        cols: dict[str, np.ndarray] = {"Speed": df["Speed"].to_numpy(dtype=float), "a_lon": a_lon, "a_lat": a_lat}
        for name, src in (("Throttle", "Throttle"), ("RPM", "RPM"), ("Gear", "nGear"), ("Gear", "Gear")):
            if src in df.columns and name not in cols:
                cols[name] = pd.to_numeric(df[src], errors="coerce").ffill().bfill().fillna(0).to_numpy(dtype=float)
        if "Brake" in df.columns:
            cols["Brake"] = df["Brake"].astype(float).fillna(0).to_numpy()
        if "DRS" in df.columns:
            # FastF1 DRS codes >= 10 mean the flap is open.
            cols["DRS"] = (pd.to_numeric(df["DRS"], errors="coerce").fillna(0) >= 10).astype(float).to_numpy()

        used = [c for c in _LATENT_CHANNELS if c in cols]
        if len(used) < 3:
            return None
        mat = np.column_stack([cols[c] for c in used])
        std = mat.std(axis=0)
        std[std < 1e-9] = 1.0                       # constant channel: avoid dividing by zero
        zs = (mat - mat.mean(axis=0)) / std
        # PCA by SVD: rows of vt are principal axes; singular values give variance shares.
        _, s, vt = np.linalg.svd(zs, full_matrices=False)
        k_eff = int(max(1, min(k, len(used))))
        z = _smooth_cols(zs @ vt[:k_eff].T)
        var = (s ** 2) / max(float((s ** 2).sum()), 1e-12)

        return {
            "driver": driver, "lap_num": lap_num, "k": k_eff, "channels": used,
            "t": t, "distance": df["Distance"].to_numpy(dtype=float),
            "z": z, "explained_variance": var[:k_eff],
            "speed": cols["Speed"], "a_lon": a_lon, "a_lat": a_lat,
            "throttle": cols.get("Throttle", np.zeros(len(df))),
            "brake": cols.get("Brake", np.zeros(len(df))),
            "rpm": cols.get("RPM", np.zeros(len(df))),
            "gear": cols.get("Gear", np.zeros(len(df))),
            "drs": cols.get("DRS", np.zeros(len(df))),
            # Without position data the renderer falls back to a progress line on distance.
            "x": df["X"].to_numpy(dtype=float) if has_xy else df["Distance"].to_numpy(dtype=float),
            "y": df["Y"].to_numpy(dtype=float) if has_xy else np.zeros(len(df)),
            "has_xy": bool(has_xy),
        }
    except Exception:
        return None


def _smooth_cols(m: np.ndarray, window: int = 5) -> np.ndarray:
    """Apply ``_smooth`` to every column of a 2-D array."""
    return np.column_stack([_smooth(m[:, i], window) for i in range(m.shape[1])])


def _extract_brag_worthy_moments(
    sess_k: str,
    driver: str,
    laps_df: pd.DataFrame,
    latent_data: dict,
) -> list[dict]:
    """Find the lap's highlight moments: top speed, peak braking, best apex, purple / PB sectors.

    Each moment is ``{"type", "label", "t_s", "distance_m", "value"}`` (time since lap start,
    sorted by time). Sector moments need ``laps_df`` (session-wide best sector times) and
    are placed where the sector ends. Returns ``[]`` for missing data.
    """
    moments: list[dict] = []
    try:
        if not latent_data:
            return moments
        t, dist = latent_data["t"], latent_data["distance"]
        speed, a_lon = latent_data["speed"], latent_data["a_lon"]

        i = int(np.argmax(speed))
        drs = " + DRS" if latent_data["drs"][i] > 0.5 else ""
        moments.append({"type": "top_speed", "label": f"{speed[i]:.1f} km/h TOP SPEED{drs}",
                        "t_s": float(t[i]), "distance_m": float(dist[i]), "value": float(speed[i])})

        j = int(np.argmin(a_lon))
        if a_lon[j] < -0.5:     # ignore laps with no real braking event
            moments.append({"type": "peak_braking", "label": f"{abs(a_lon[j]):.2f} G PEAK BRAKING",
                            "t_s": float(t[j]), "distance_m": float(dist[j]), "value": float(abs(a_lon[j]))})

        # Apex velocity: the HIGHEST minimum speed among genuine corners, i.e. speed minima with
        # at least 20 km/h of prominence (so straight-line wobble is ignored) - the quickest
        # corner on the lap. find_peaks on -speed is independent of the sampling rate.
        from scipy.signal import find_peaks
        mins, _ = find_peaks(-speed, prominence=20)
        if len(mins):
            n = int(max(mins, key=lambda idx: speed[idx]))
            moments.append({"type": "apex_speed", "label": f"{speed[n]:.0f} km/h APEX SPEED",
                            "t_s": float(t[n]), "distance_m": float(dist[n]), "value": float(speed[n])})

        # Sectors: purple = session best, PB = the driver's own best (only if not purple).
        if laps_df is not None and not laps_df.empty and "LapNumber" in laps_df.columns:
            mine = laps_df[laps_df["Driver"] == driver]
            row = mine[mine["LapNumber"] == latent_data["lap_num"]]
            if not row.empty:
                row = row.iloc[0]
                elapsed = 0.0
                for n in (1, 2, 3):
                    col = f"Sector{n}Time"
                    if col not in laps_df.columns or pd.isna(row.get(col)):
                        break
                    sec = row[col].total_seconds()
                    elapsed += sec
                    best_all = laps_df[col].dropna().dt.total_seconds().min()
                    best_own = mine[col].dropna().dt.total_seconds().min()
                    kind = "PURPLE" if sec <= best_all + 1e-6 else ("PERSONAL BEST" if sec <= best_own + 1e-6 else None)
                    if kind:
                        at = min(elapsed, float(t[-1]))
                        moments.append({"type": "purple_sector" if kind == "PURPLE" else "pb_sector",
                                        "label": f"{kind} SECTOR {n}", "t_s": float(at),
                                        "distance_m": float(np.interp(at, t, dist)), "value": sec})
        return sorted(moments, key=lambda m: m["t_s"])
    except Exception:
        return moments


def _latent_frame_times(
    latent_data: dict,
    target_fps: int = 30,
    speed: float = 1.0,
    clips: list[tuple[float, float]] | None = None,
) -> np.ndarray:
    """Lap-time (s) of every video frame.

    The whole lap by default; with ``clips`` (``[(t0, t1), ...]``) only those windows, back to
    back - used by the Peak Moments Reel. ``speed`` is the playback multiplier.
    """
    end = float(latent_data["t"][-1])
    windows = clips or [(0.0, end)]
    parts = []
    for t0, t1 in windows:
        t0, t1 = max(0.0, float(t0)), min(end, float(t1))
        if t1 <= t0:
            continue
        parts.append(np.linspace(t0, t1, max(2, int(round((t1 - t0) / max(speed, 1e-6) * target_fps)))))
    return np.concatenate(parts) if parts else np.linspace(0.0, end, 2)


def _interpolate_latent_trajectory(
    latent_data: dict,
    target_fps: int = 30,
    speed: float = 1.0,
    clips: list[tuple[float, float]] | None = None,
) -> np.ndarray:
    """Cubic-spline the latent trajectory onto a fixed frame clock (see ``_latent_frame_times``).

    Returns an ``(n_frames, k)`` array: smooth coordinates for camera tracking and HUD needles.
    """
    from scipy.interpolate import CubicSpline
    frame_t = _latent_frame_times(latent_data, target_fps, speed, clips)
    return CubicSpline(latent_data["t"], latent_data["z"], axis=0)(frame_t)


# ── Tyre Stint Pace Degradation Matrix & Pit Window Re-optimisation (#196) ────
# CHANGE (#196): everything below is new. Simulates alternative race strategies from
# the observed, fuel-decoupled tyre degradation of the whole field.
# Split so the maths is testable without FastF1:
#   _build_compound_deg_models  — pure: laps → per-compound zero-fuel pace model
#   _compound_lap_time          — pure: model + tyre age → lap time
#   _optimise_strategies        — pure: exhaustive 0/1/2-stop solver (prefix sums)
#   _simulate_strategy          — pure: stint plan → lap-by-lap race trace
#   _extract_actual_strategy    — pure: the driver's real stint plan
#   _analyse_undercut_risk      — pure: ±3-lap undercut / rejoin-traffic window
#   _build_strategy_simulation  — cached: wires the above together for the UI

# ── Review notes (#196): strategy simulator ───────────────────────────────────
#  - Pace model per dry compound, in zero-fuel seconds:
#        t(age) = base + lin·age + quad·age² + CLIFF_K·max(0, age − cliff)²
#    base / lin / quad are medians over every qualifying stint in the field
#    (_build_fuel_decoupled_tyre_deg), so one outlier stint cannot skew a compound.
#    lin is floored at STRAT_MIN_DEG_S (track evolution can make raw slopes negative,
#    which would make the solver run one set to the flag) and quad is clipped to
#    [0, STRAT_MAX_QUAD] because quadratic fits on short stints are noisy.
#  - The cliff term is an extrapolation guard: past the fitted cliff lap (or, with no
#    cliff estimate, 1.25 × the longest observed stint) pace falls away quadratically.
#    Without it the solver happily proposes 45-lap soft stints the data never saw.
#  - A compound nobody ran is estimated from a reference compound with typical
#    Pirelli step offsets (STRAT_COMPOUND_OFFSETS) and flagged source="estimated".
#  - Fuel burn is identical for every strategy over the same laps, so it is added as
#    a constant; it shifts absolute race time but never changes the ranking.
#  - The solver is exhaustive, not heuristic: stint costs are O(1) prefix-sum lookups,
#    so every compound sequence × pit lap combination for 0–2 stops is evaluated
#    (≈ 40k candidates for a 57-lap race, well under 100 ms). Starting fresh, the
#    two-dry-compound rule is enforced; re-optimising mid-race it counts compounds
#    already used.
#  - Pit loss is the circuit's net pit loss (in-lap + out-lap − 2 × racing lap) from
#    _build_pit_transit_data, which is exactly the race-time cost of one stop.
#  - Undercut threat: a car behind by g seconds can undercut if the fresh-tyre gain over
#    the next STRAT_UNDERCUT_LAPS laps exceeds g. Rejoin position counts cars whose
#    session clock at that lap is below ours + pit loss. Known limitation: after the
#    driver's real stop the timing already contains that stop, so those rows are
#    flagged after_actual_stop and should be read as indicative only.
#  - Risk scores are documented heuristics (0–100), not probabilities.
#  - NOT verified: browser rendering and results on every real FastF1 race.
STRAT_DRY_COMPOUNDS = ("SOFT", "MEDIUM", "HARD")
STRAT_MIN_DEG_S = 0.005          # floor on linear degradation (s/lap per lap of age)
STRAT_MAX_QUAD = 0.004           # ceiling on the quadratic wear term
STRAT_CLIFF_K = 0.05             # s/lap² penalty past the cliff
STRAT_CLIFF_EXTRAP = 1.25        # cliff fallback = 1.25 × longest observed stint
STRAT_MIN_STINT_LAPS = 5         # shortest planned stint the solver considers
STRAT_WINDOW_TOL_S = 1.0         # pit window = laps within 1 s of the sequence optimum
STRAT_UNDERCUT_LAPS = 3          # laps over which the fresh-tyre gain is counted
STRAT_TRAFFIC_GAP_S = 1.0        # cars within ±1 s of the rejoin point = traffic
STRAT_DEFAULT_PIT_LOSS_S = 22.0  # used when the circuit has no measured pit loss
# Typical step from MEDIUM: base pace offset (s) and degradation multiplier.
STRAT_COMPOUND_OFFSETS = {
    "SOFT":   {"base": -0.35, "deg": 1.6},
    "MEDIUM": {"base": 0.0,   "deg": 1.0},
    "HARD":   {"base": 0.35,  "deg": 0.6},
}


def _build_compound_deg_models(
    laps_df: pd.DataFrame,
    fuel_effect: float = 0.035,
    drivers: list[str] | None = None,
) -> dict | None:
    """Pool every driver's fuel-decoupled stint fits into one pace model per dry compound."""
    if laps_df is None or laps_df.empty or "Driver" not in laps_df.columns:
        return None
    try:
        total_laps = int(laps_df["LapNumber"].max())
    except Exception:
        total_laps = None

    per_cmp: dict[str, list[dict]] = {c: [] for c in STRAT_DRY_COMPOUNDS}
    for drv in (drivers or list(laps_df["Driver"].dropna().unique())):
        stints = _build_fuel_decoupled_tyre_deg(str(drv), laps_df, fuel_effect=fuel_effect, total_laps=total_laps)
        for s in stints or []:
            cmp = str(s.get("compound", "")).upper()
            if cmp in per_cmp:
                per_cmp[cmp].append(s)

    models: dict[str, dict] = {}
    for cmp, stints in per_cmp.items():
        if not stints:
            continue
        lin = float(np.median([s["fuel_corrected_slope"] if fuel_effect > 0 else s["raw_slope"] for s in stints]))
        base = float(np.median([s["fuel_corrected_base_pace"] if fuel_effect > 0 else s["raw_base_pace"] for s in stints]))
        quads = [s["quad_coeffs"][0] for s in stints if s.get("quad_coeffs")]
        quad = float(np.clip(np.median(quads), 0.0, STRAT_MAX_QUAD)) if quads else 0.0
        cliffs = [s["cliff_lap"] for s in stints if s.get("cliff_lap")]
        max_life = int(max(s["last_tyre_life"] for s in stints))
        cliff = int(np.median(cliffs)) if cliffs else int(round(max_life * STRAT_CLIFF_EXTRAP))
        models[cmp] = {
            "compound": cmp,
            "base": base,
            "lin": max(lin, STRAT_MIN_DEG_S),
            "raw_lin": lin,
            "quad": quad,
            "cliff": max(cliff, STRAT_MIN_STINT_LAPS),
            "max_observed_life": max_life,
            "n_stints": len(stints),
            "source": "observed",
        }

    if not models:
        return None

    # Estimate any dry compound nobody ran from the closest observed reference.
    ref_cmp = "MEDIUM" if "MEDIUM" in models else next(iter(models))
    ref = models[ref_cmp]
    ref_off = STRAT_COMPOUND_OFFSETS[ref_cmp]
    for cmp in STRAT_DRY_COMPOUNDS:
        if cmp in models:
            continue
        off = STRAT_COMPOUND_OFFSETS[cmp]
        deg_ratio = off["deg"] / ref_off["deg"]
        models[cmp] = {
            "compound": cmp,
            "base": ref["base"] + (off["base"] - ref_off["base"]),
            "lin": max(ref["lin"] * deg_ratio, STRAT_MIN_DEG_S),
            "raw_lin": ref["raw_lin"] * deg_ratio,
            "quad": min(ref["quad"] * deg_ratio, STRAT_MAX_QUAD),
            "cliff": max(int(round(ref["cliff"] / deg_ratio)), STRAT_MIN_STINT_LAPS),
            "max_observed_life": 0,
            "n_stints": 0,
            "source": "estimated",
        }
    return models


def _compound_lap_time(model: dict, age: np.ndarray | float) -> np.ndarray | float:
    """Zero-fuel lap time (s) on ``model``'s compound at tyre age ``age`` (laps, 1 = first lap)."""
    a = np.asarray(age, dtype=float)
    over = np.maximum(a - model["cliff"], 0.0)
    return model["base"] + model["lin"] * a + model["quad"] * a**2 + STRAT_CLIFF_K * over**2


def _stint_prefix_sums(models: dict, max_age: int) -> dict[str, np.ndarray]:
    """Cumulative stint time per compound: ``P[c][n]`` = time of ages 1..n (``P[c][0]`` = 0)."""
    ages = np.arange(1, max_age + 1, dtype=float)
    return {c: np.concatenate([[0.0], np.cumsum(_compound_lap_time(m, ages))]) for c, m in models.items()}


def _fuel_constant(total_laps: int, start_lap: int, fuel_effect: float) -> float:
    """Fuel-mass time over laps start_lap+1..total_laps (identical for every strategy)."""
    laps = np.arange(start_lap + 1, total_laps + 1)
    return float(fuel_effect * np.clip(total_laps - laps, 0, None).sum())


def _strategy_risk(compounds: list[str], lengths: list[int], start_ages: list[int], models: dict) -> dict:
    """Heuristic 0–100 risk: 12/stop, 6/lap past the cliff, 2/lap inside the 3-lap cliff margin."""
    over = margin = 0
    for cmp, n, a0 in zip(compounds, lengths, start_ages):
        cliff = models[cmp]["cliff"]
        end_age = a0 + n
        over += max(0, end_age - cliff)
        margin += max(0, min(end_age, cliff) - max(a0, cliff - 3))
    stops = len(compounds) - 1
    score = int(min(100, 12 * stops + 6 * over + 2 * margin))
    level = "Low" if score < 30 else ("Medium" if score < 60 else "High")
    return {"score": score, "level": level, "laps_over_cliff": int(over), "laps_in_cliff_margin": int(margin)}


def _optimise_strategies(
    models: dict,
    total_laps: int,
    pit_loss_s: float,
    fuel_effect: float = 0.0,
    start_lap: int = 0,
    current_compound: str | None = None,
    current_tyre_age: int = 0,
    used_compounds: tuple | list = (),
    max_stops: int = 2,
    min_stint_laps: int = STRAT_MIN_STINT_LAPS,
    top_n: int = 10,
) -> dict | None:
    """Exhaustively rank 0/1/2-stop plans for laps start_lap+1..total_laps and find pit windows."""
    if not models or total_laps is None or total_laps <= start_lap:
        return None
    remaining = int(total_laps - start_lap)
    cmps = [c for c in STRAT_DRY_COMPOUNDS if c in models]
    mid_race = current_compound is not None
    if mid_race and current_compound not in models:
        return None
    a0 = int(max(current_tyre_age, 0)) if mid_race else 0
    used = {str(c).upper() for c in used_compounds} | ({current_compound} if mid_race else set())

    P = _stint_prefix_sums(models, remaining + a0 + 2)
    fuel_c = _fuel_constant(total_laps, start_lap, fuel_effect)

    def cost(c: str, start_age: int, n: int) -> float:
        return float(P[c][start_age + n] - P[c][start_age])

    def legal(seq: tuple) -> bool:
        return len(used | set(seq)) >= 2

    first_opts = [current_compound] if mid_race else cmps
    first_min = 1 if mid_race else min_stint_laps
    cands: list[dict] = []

    def add(seq: tuple, pits: list[int], lengths: list[int], total: float) -> None:
        starts = [a0 if mid_race else 0] + [0] * (len(seq) - 1)
        cands.append({
            "stops": len(seq) - 1,
            "compounds": list(seq),
            "pit_laps": pits,
            "stint_lengths": lengths,
            "start_ages": starts,
            "total_time_s": total + fuel_c,
        })

    # 0 stops (only legal mid-race once a second compound has been used).
    if mid_race and legal((current_compound,)):
        add((current_compound,), [], [remaining], cost(current_compound, a0, remaining))

    # 1 stop.
    if max_stops >= 1:
        for c1 in first_opts:
            s1 = a0 if mid_race else 0
            for c2 in cmps:
                if not legal((c1, c2)):
                    continue
                for n1 in range(first_min, remaining - min_stint_laps + 1):
                    n2 = remaining - n1
                    add((c1, c2), [start_lap + n1], [n1, n2],
                        cost(c1, s1, n1) + cost(c2, 0, n2) + pit_loss_s)

    # 2 stops: vectorised over the second pit lap for each (c1, c2, c3, n1).
    if max_stops >= 2:
        for c1 in first_opts:
            s1 = a0 if mid_race else 0
            for c2 in cmps:
                for c3 in cmps:
                    if not legal((c1, c2, c3)):
                        continue
                    for n1 in range(first_min, remaining - 2 * min_stint_laps + 1):
                        n2 = np.arange(min_stint_laps, remaining - n1 - min_stint_laps + 1)
                        if n2.size == 0:
                            continue
                        n3 = remaining - n1 - n2
                        tot = (cost(c1, s1, n1) + P[c2][n2] + P[c3][n3] + 2 * pit_loss_s)
                        k = int(np.argmin(tot))
                        add((c1, c2, c3), [start_lap + n1, start_lap + n1 + int(n2[k])],
                            [n1, int(n2[k]), int(n3[k])], float(tot[k]))

    if not cands:
        return None

    # Collapse to the best timing per compound sequence, then rank.
    best_by_seq: dict[tuple, dict] = {}
    for c in cands:
        key = tuple(c["compounds"])
        if key not in best_by_seq or c["total_time_s"] < best_by_seq[key]["total_time_s"]:
            best_by_seq[key] = c
    ranked = sorted(best_by_seq.values(), key=lambda c: c["total_time_s"])
    best_t = ranked[0]["total_time_s"]

    def windows(plan: dict) -> list[tuple[int, int]]:
        """For each stop, the pit laps (others fixed) within STRAT_WINDOW_TOL_S of the plan."""
        out = []
        seq, pits = plan["compounds"], plan["pit_laps"]
        for i in range(len(pits)):
            ok = []
            lo = (pits[i - 1] + min_stint_laps) if i > 0 else start_lap + first_min
            hi = (pits[i + 1] - min_stint_laps) if i + 1 < len(pits) else total_laps - min_stint_laps
            for p in range(lo, hi + 1):
                trial = list(pits)
                trial[i] = p
                bounds = [start_lap] + trial + [total_laps]
                lens = [bounds[j + 1] - bounds[j] for j in range(len(seq))]
                t = sum(cost(seq[j], (a0 if (mid_race and j == 0) else 0), lens[j]) for j in range(len(seq)))
                t += len(pits) * pit_loss_s + fuel_c
                if t - plan["total_time_s"] <= STRAT_WINDOW_TOL_S:
                    ok.append(p)
            out.append((min(ok), max(ok)) if ok else (pits[i], pits[i]))
        return out

    for plan in ranked:
        plan["delta_s"] = round(plan["total_time_s"] - best_t, 3)
        plan["risk"] = _strategy_risk(plan["compounds"], plan["stint_lengths"], plan["start_ages"], models)
        plan["label"] = " → ".join(c[0] for c in plan["compounds"])

    top = ranked[:top_n]
    for plan in top:
        plan["windows"] = windows(plan)

    best_by_stops: dict[int, dict] = {}
    for plan in ranked:
        best_by_stops.setdefault(plan["stops"], plan)
    for plan in best_by_stops.values():
        if "windows" not in plan:
            plan["windows"] = windows(plan)

    return {
        "best": ranked[0],
        "best_by_stops": best_by_stops,
        "ranked": top,
        "n_candidates": len(cands),
        "start_lap": start_lap,
        "total_laps": total_laps,
        "pit_loss_s": pit_loss_s,
    }


def _simulate_strategy(
    models: dict,
    compounds: list[str],
    stint_lengths: list[int],
    pit_loss_s: float,
    total_laps: int,
    fuel_effect: float = 0.0,
    start_lap: int = 0,
    start_ages: list[int] | None = None,
) -> dict | None:
    """Lap-by-lap trace of a stint plan: lap times, cumulative time, pit laps, tyre ages."""
    if not models or not compounds or len(compounds) != len(stint_lengths):
        return None
    if any(c not in models for c in compounds):
        return None
    starts = start_ages or [0] * len(compounds)
    laps, times, ages, cmp_col, pit_laps = [], [], [], [], []
    lap = start_lap
    for i, (cmp, n) in enumerate(zip(compounds, stint_lengths)):
        age_seq = np.arange(starts[i] + 1, starts[i] + n + 1)
        lt = _compound_lap_time(models[cmp], age_seq)
        for j in range(n):
            lap += 1
            t = float(lt[j]) + fuel_effect * max(total_laps - lap, 0)
            if j == n - 1 and i < len(compounds) - 1:
                t += pit_loss_s
                pit_laps.append(lap)
            laps.append(lap)
            times.append(t)
            ages.append(int(age_seq[j]))
            cmp_col.append(cmp)
    cum = np.cumsum(times)
    return {
        "lap_numbers": laps,
        "lap_times": times,
        "cumulative": cum.tolist(),
        "tyre_age": ages,
        "compound": cmp_col,
        "pit_laps": pit_laps,
        "compounds": list(compounds),
        "stint_lengths": list(stint_lengths),
        "total_time_s": float(cum[-1]) if len(cum) else 0.0,
    }


def _extract_actual_strategy(driver: str, laps_df: pd.DataFrame) -> dict | None:
    """The driver's real stint plan: compounds, stint lengths, pit laps and starting tyre ages."""
    try:
        laps = laps_df[laps_df["Driver"] == driver].sort_values("LapNumber")
        if laps.empty or "Stint" not in laps.columns:
            return None
        compounds, lengths, starts, pits = [], [], [], []
        for _, grp in laps.dropna(subset=["Stint"]).groupby("Stint", sort=True):
            cmp_vals = grp["Compound"].dropna().astype(str).str.upper()
            cmp = cmp_vals.mode().iloc[0] if not cmp_vals.empty else "UNKNOWN"
            first_life = grp["TyreLife"].dropna().iloc[0] if "TyreLife" in grp and grp["TyreLife"].notna().any() else 1
            compounds.append(cmp)
            lengths.append(int(grp["LapNumber"].max() - grp["LapNumber"].min() + 1))
            starts.append(int(max(float(first_life) - 1, 0)))
            pits.append(int(grp["LapNumber"].max()))
        if not compounds:
            return None
        return {
            "compounds": compounds,
            "stint_lengths": lengths,
            "start_ages": starts,
            "pit_laps": pits[:-1],
            "first_lap": int(laps["LapNumber"].min()),
            "last_lap": int(laps["LapNumber"].max()),
        }
    except Exception:
        return None


def _splice_reoptimised_sim(actual_sim: dict | None, tail_sim: dict | None, reopt_lap: int,
                            pit_loss_s: float = 0.0) -> dict | None:
    """Join the actual trace up to ``reopt_lap`` with a re-optimised trace for the remaining laps."""
    if not actual_sim or not tail_sim:
        return None
    k = sum(1 for l in actual_sim["lap_numbers"] if l <= reopt_lap)
    if k == 0:
        return None
    # Truncate the actual stint plan at reopt_lap; the re-optimised first stint continues it.
    compounds, lengths, done = [], [], 0
    for cmp, n in zip(actual_sim["compounds"], actual_sim["stint_lengths"]):
        take = min(n, k - done)
        if take <= 0:
            break
        compounds.append(cmp)
        lengths.append(take)
        done += take
    if compounds and tail_sim["compounds"] and compounds[-1] == tail_sim["compounds"][0]:
        lengths[-1] += tail_sim["stint_lengths"][0]
        compounds += tail_sim["compounds"][1:]
        lengths += tail_sim["stint_lengths"][1:]
    else:
        compounds += tail_sim["compounds"]
        lengths += tail_sim["stint_lengths"]
    head = list(actual_sim["lap_times"][:k])
    # A real stop on reopt_lap itself is replaced by the re-optimised plan (which may stay out).
    if reopt_lap in actual_sim["pit_laps"]:
        head[-1] -= pit_loss_s
    times = head + tail_sim["lap_times"]
    cum = np.cumsum(times)
    return {
        "lap_numbers": actual_sim["lap_numbers"][:k] + tail_sim["lap_numbers"],
        "lap_times": times,
        "cumulative": cum.tolist(),
        "tyre_age": actual_sim["tyre_age"][:k] + tail_sim["tyre_age"],
        "compound": actual_sim["compound"][:k] + tail_sim["compound"],
        "pit_laps": [p for p in actual_sim["pit_laps"] if p < reopt_lap] + tail_sim["pit_laps"],
        "compounds": compounds,
        "stint_lengths": lengths,
        "total_time_s": float(cum[-1]),
    }


def _undercut_gain(models: dict, current_compound: str, tyre_age: int, new_compound: str,
                   n_laps: int = STRAT_UNDERCUT_LAPS) -> float:
    """Time a fresh set of ``new_compound`` gains over ``n_laps`` versus staying out on worn tyres."""
    if current_compound not in models or new_compound not in models:
        return 0.0
    k = np.arange(1, n_laps + 1)
    old = _compound_lap_time(models[current_compound], tyre_age + k)
    new = _compound_lap_time(models[new_compound], k)
    return float(np.sum(old - new))


def _analyse_undercut_risk(
    driver: str,
    laps_df: pd.DataFrame,
    pit_lap: int,
    pit_loss_s: float,
    models: dict,
    new_compound: str,
    window: int = 3,
    actual_pit_laps: list[int] | None = None,
) -> list[dict]:
    """Per lap in pit_lap ± window: running / rejoin position, rejoin traffic and undercut threats."""
    rows: list[dict] = []
    if laps_df is None or laps_df.empty or "Time" not in laps_df.columns:
        return rows
    d = laps_df[["Driver", "LapNumber", "Time", "Compound", "TyreLife"]].copy()
    d["t"] = pd.to_timedelta(d["Time"]).dt.total_seconds()
    total = int(d["LapNumber"].max())
    first_actual = min(actual_pit_laps) if actual_pit_laps else None

    for lap in range(max(1, pit_lap - window), min(total - 1, pit_lap + window) + 1):
        at = d[d["LapNumber"] == lap].dropna(subset=["t"])
        me = at[at["Driver"] == driver]
        if me.empty:
            continue
        my_t = float(me["t"].iloc[0])
        others = at[at["Driver"] != driver]["t"].to_numpy(dtype=float)
        cur_cmp = str(me["Compound"].iloc[0]).upper()
        age = int(me["TyreLife"].iloc[0]) if pd.notna(me["TyreLife"].iloc[0]) else lap
        gain = _undercut_gain(models, cur_cmp, age, new_compound)
        rejoin_t = my_t + pit_loss_s
        behind = others - my_t
        threats = int(np.sum((behind > 0) & (behind < gain)))
        traffic = int(np.sum(np.abs(others - rejoin_t) <= STRAT_TRAFFIC_GAP_S))
        run_pos = 1 + int(np.sum(others < my_t))
        rejoin_pos = 1 + int(np.sum(others < rejoin_t))
        ahead = others[others < rejoin_t]
        after = others[others > rejoin_t]
        lost = rejoin_pos - run_pos
        risk = int(min(100, 30 * threats + 20 * traffic + 5 * max(lost, 0)))
        rows.append({
            "lap": lap,
            "is_plan_lap": lap == pit_lap,
            "running_pos": run_pos,
            "rejoin_pos": rejoin_pos,
            "positions_lost": lost,
            "gap_ahead_on_rejoin_s": round(float(rejoin_t - ahead.max()), 2) if ahead.size else None,
            "gap_behind_on_rejoin_s": round(float(after.min() - rejoin_t), 2) if after.size else None,
            "rejoin_traffic": traffic,
            "undercut_gain_s": round(gain, 2),
            "undercut_threats": threats,
            "risk": risk,
            "risk_level": "Low" if risk < 30 else ("Medium" if risk < 60 else "High"),
            "compound": cur_cmp,
            "tyre_age": age,
            "after_actual_stop": bool(first_actual is not None and lap > first_actual),
        })
    return rows


@st.cache_data(show_spinner=False, ttl=3600)
def _build_strategy_simulation(
    sess_k: str,
    laps_df: pd.DataFrame,
    driver: str,
    pit_loss_s: float = STRAT_DEFAULT_PIT_LOSS_S,
    fuel_effect: float = 0.035,
    reopt_lap: int | None = None,
) -> dict | None:
    """Degradation matrix, optimal 1/2-stop plans, actual vs optimal trace, re-optimisation and undercut risk."""
    try:
        if laps_df is None or laps_df.empty:
            return None
        models = _build_compound_deg_models(laps_df, fuel_effect=fuel_effect)
        if not models:
            return None
        total_laps = int(laps_df["LapNumber"].max())
        opt = _optimise_strategies(models, total_laps, pit_loss_s, fuel_effect=fuel_effect)
        if not opt:
            return None

        sims: dict[str, dict] = {}
        for stops, plan in sorted(opt["best_by_stops"].items()):
            sim = _simulate_strategy(models, plan["compounds"], plan["stint_lengths"], pit_loss_s,
                                     total_laps, fuel_effect, start_ages=plan["start_ages"])
            if sim:
                sims[f"Optimal {stops}-stop ({plan['label']})"] = sim

        actual = _extract_actual_strategy(driver, laps_df)
        actual_sim = None
        if actual and actual["first_lap"] == 1 and actual["last_lap"] == total_laps:
            actual_sim = _simulate_strategy(models, actual["compounds"], actual["stint_lengths"], pit_loss_s,
                                            total_laps, fuel_effect, start_ages=actual["start_ages"])
            if actual_sim:
                label = " → ".join(c[0] for c in actual["compounds"])
                sims[f"Actual ({label})"] = actual_sim

        # Re-optimise the rest of the race from the driver's tyre state at reopt_lap.
        reopt = None
        d_laps = laps_df[laps_df["Driver"] == driver].sort_values("LapNumber")
        if reopt_lap and not d_laps.empty and 0 < reopt_lap < total_laps - 1:
            row = d_laps[d_laps["LapNumber"] == reopt_lap]
            if not row.empty:
                cur_cmp = str(row["Compound"].iloc[0]).upper()
                age = int(row["TyreLife"].iloc[0]) if pd.notna(row["TyreLife"].iloc[0]) else reopt_lap
                used = d_laps[d_laps["LapNumber"] <= reopt_lap]["Compound"].dropna().astype(str).str.upper().unique()
                if cur_cmp in models:
                    r = _optimise_strategies(models, total_laps, pit_loss_s, fuel_effect=fuel_effect,
                                             start_lap=reopt_lap, current_compound=cur_cmp,
                                             current_tyre_age=age, used_compounds=tuple(used))
                    if r:
                        reopt = {**r, "current_compound": cur_cmp, "current_tyre_age": age, "lap": reopt_lap}
                        rb = r["best"]
                        tail = _simulate_strategy(models, rb["compounds"], rb["stint_lengths"], pit_loss_s,
                                                  total_laps, fuel_effect, start_lap=reopt_lap,
                                                  start_ages=rb["start_ages"])
                        spliced = _splice_reoptimised_sim(actual_sim, tail, reopt_lap, pit_loss_s) if actual_sim else None
                        if spliced:
                            reopt["spliced_total_s"] = spliced["total_time_s"]
                            reopt["gain_vs_actual_s"] = round(actual_sim["total_time_s"] - spliced["total_time_s"], 3)
                            sims[f"Re-optimised from L{reopt_lap} ({rb['label']})"] = spliced

        # Undercut / rejoin window around the best plan's first stop.
        undercut = []
        best = opt["best"]
        if best["pit_laps"]:
            undercut = _analyse_undercut_risk(
                driver, laps_df, best["pit_laps"][0], pit_loss_s, models,
                new_compound=best["compounds"][1],
                actual_pit_laps=actual["pit_laps"] if actual else None,
            )

        actual_delta = None
        if actual_sim:
            actual_delta = round(actual_sim["total_time_s"] - best["total_time_s"], 3)

        return {
            "models": models,
            "optimisation": opt,
            "sims": sims,
            "actual": actual,
            "actual_delta_s": actual_delta,
            "reopt": reopt,
            "undercut": undercut,
            "total_laps": total_laps,
            "pit_loss_s": pit_loss_s,
            "fuel_effect": fuel_effect,
        }
    except Exception:
        return None


# ── Driver Driving Style DNA & Apex Aggression Spider Radar (#197) ───────────
# ── Review notes (#197) ──
# Multi-dimensional driving style profiling across 6 normalised (0–100) axes:
#   1. Trail-Braking Modulation  — brake-to-apex overlap depth & deceleration decay smoothness
#   2. Throttle Aggression       — post-apex throttle ramp rate (%/m) & initial pick-up distance
#   3. Steering Smoothness       — direct Steering rotational velocity variance when present,
#                                  with graceful fallback to X/Y trajectory yaw-rate smoothness
#                                  (FastF1 car data omits Steering on standard live-timing feeds)
#   4. RPM Exploitation          — upshift RPM vs rev ceiling & redline shift share vs short-shifts
#   5. Apex Speed Commitment     — apex minimum speed retention (v_apex / v_entry) & carry speed
#   6. High-Speed Aero Confidence — lateral/combined G-force & speed retention in >180 km/h turns
# All helpers are pure functions of plain DataFrames and lists so they are fast, deterministic,
# and directly testable without network access or FastF1 Session objects.

DNA_AXES: list[tuple[str, str]] = [
    ("trail_braking", "Trail-Braking Modulation"),
    ("throttle_aggression", "Throttle Aggression"),
    ("steering_smoothness", "Steering Smoothness"),
    ("rpm_exploitation", "RPM Exploitation"),
    ("apex_commitment", "Apex Speed Commitment"),
    ("aero_confidence", "High-Speed Aero Confidence"),
]


def _detect_corner_apexes(
    tel_df: pd.DataFrame,
    corner_distances: list[float] | None = None,
) -> list[float]:
    """Return sorted corner apex distances (m), using circuit_info corners or local speed minima."""
    if tel_df is None or tel_df.empty or "Distance" not in tel_df.columns or "Speed" not in tel_df.columns:
        return []

    dist = pd.to_numeric(tel_df["Distance"], errors="coerce").to_numpy(dtype=float)
    speed = pd.to_numeric(tel_df["Speed"], errors="coerce").to_numpy(dtype=float)
    valid = np.isfinite(dist) & np.isfinite(speed)
    if valid.sum() < 10:
        return []
    dist = dist[valid]
    speed = speed[valid]
    d_min, d_max = float(dist.min()), float(dist.max())

    if corner_distances:
        cleaned = sorted(
            float(c) for c in corner_distances
            if c is not None and np.isfinite(c) and (d_min + 20.0) <= float(c) <= (d_max - 20.0)
        )
        if cleaned:
            return cleaned

    # Auto-detect local speed minima when circuit_info corners are unavailable.
    n = len(speed)
    candidates: list[tuple[float, float]] = []
    for i in range(2, n - 2):
        lo = max(0, i - 12)
        hi = min(n, i + 13)
        win_min = float(np.min(speed[lo:hi]))
        if speed[i] > win_min + 1e-6:
            continue
        pre_lo = max(0, i - 45)
        post_hi = min(n, i + 45)
        entry_drop = float(np.max(speed[pre_lo:i + 1]) - speed[i])
        exit_gain = float(np.max(speed[i:post_hi]) - speed[i])
        if entry_drop >= 14.0 and exit_gain >= 10.0:
            candidates.append((float(dist[i]), float(speed[i])))

    # Enforce minimum separation of 110 m between distinct corners (keep deeper minimum).
    merged: list[tuple[float, float]] = []
    for d_c, v_c in candidates:
        if not merged or (d_c - merged[-1][0]) >= 110.0:
            merged.append((d_c, v_c))
        elif v_c < merged[-1][1]:
            merged[-1] = (d_c, v_c)

    return [d_c for d_c, _ in merged]


def _classify_driving_style(axes: dict[str, float]) -> tuple[str, str]:
    """Map the 6 normalised DNA axis scores (0–100) to a driving style archetype and description."""
    if not axes:
        return ("Balanced All-Rounder", "Consistent multi-phase cornering balance across all six telemetry dimensions.")

    tb = float(axes.get("trail_braking", 50.0))
    ta = float(axes.get("throttle_aggression", 50.0))
    ss = float(axes.get("steering_smoothness", 50.0))
    rpm = float(axes.get("rpm_exploitation", 50.0))
    ac = float(axes.get("apex_commitment", 50.0))
    aero = float(axes.get("aero_confidence", 50.0))

    vals = [tb, ta, ss, rpm, ac, aero]
    spread = max(vals) - min(vals)

    # Check if all axes are tightly clustered with no pronounced outlier
    if spread < 10.0 and 45.0 <= float(np.mean(vals)) <= 78.0:
        return (
            "Balanced All-Rounder",
            "Well-rounded telemetry signature balancing braking stability, smooth rotation, and measured traction release.",
        )

    candidates = [
        (
            "Aggressive Trail-Braker",
            tb + 0.25 * ac - 0.10 * ss,
            tb >= 62.0,
            "Carries deep braking pressure and progressive deceleration modulation right into the corner apex to rotate the car on entry.",
        ),
        (
            "Early Throttle Committer",
            ta + 0.20 * rpm - 0.10 * tb,
            ta >= 62.0,
            "Prioritises rapid corner rotation to get back to full power early with a steep post-apex throttle ramp rate.",
        ),
        (
            "Smooth Momentum Driver",
            0.55 * ss + 0.45 * ac,
            ss >= 62.0 and ac >= 55.0,
            "Minimises steering micro-corrections and scrub to preserve high minimum apex velocity and rolling momentum.",
        ),
        (
            "High-Speed Aero Specialist",
            aero + 0.25 * ac,
            aero >= 64.0,
            "Extracts high lateral G-load and minimum speed retention through fast aerodynamic corners (>180 km/h).",
        ),
        (
            "Rev-Band Exploiter",
            rpm + 0.20 * ta,
            rpm >= 65.0,
            "Stretches every gear to the upper rev ceiling near redline to maximise power-band deployment on corner exits.",
        ),
    ]

    qualifying = [(name, score, desc) for name, score, cond, desc in candidates if cond]
    if qualifying:
        best_name, _, best_desc = max(qualifying, key=lambda item: item[1])
        return (best_name, best_desc)

    # Fallback: pick dominant raw axis if above 58, else Balanced All-Rounder
    top_axis = max(
        [
            ("trail_braking", tb),
            ("throttle_aggression", ta),
            ("steering_smoothness", ss),
            ("rpm_exploitation", rpm),
            ("apex_commitment", ac),
            ("aero_confidence", aero),
        ],
        key=lambda kv: kv[1],
    )
    axis_to_archetype = {
        "trail_braking": (
            "Aggressive Trail-Braker",
            "Carries deep braking pressure and progressive deceleration modulation right into the corner apex.",
        ),
        "throttle_aggression": (
            "Early Throttle Committer",
            "Commits to throttle early after the apex with an assertive longitudinal traction ramp.",
        ),
        "steering_smoothness": (
            "Smooth Momentum Driver",
            "Uses low-variance steering inputs and clean trajectory arcs to minimise tyre energy scrub.",
        ),
        "rpm_exploitation": (
            "Rev-Band Exploiter",
            "Holds gears high into the rev band before upshifting to maximise straight-line acceleration.",
        ),
        "apex_commitment": (
            "Smooth Momentum Driver",
            "Prioritises high minimum apex speed retention through mid-corner rotation.",
        ),
        "aero_confidence": (
            "High-Speed Aero Specialist",
            "Demonstrates strong commitment and speed retention through high-speed aerodynamic turns.",
        ),
    }
    if top_axis[1] >= 58.0:
        return axis_to_archetype[top_axis[0]]

    return (
        "Balanced All-Rounder",
        "Consistent multi-phase cornering balance across braking, mid-corner rotation, and exit traction.",
    )


def _build_dna_benchmark_envelope(dna1: dict | None, dna2: dict | None = None) -> list[float]:
    """Build a 6-axis reference benchmark envelope (0–100) for the radar chart."""
    base = [72.0, 72.0, 74.0, 75.0, 73.0, 74.0]
    scores1 = dna1.get("scores", []) if isinstance(dna1, dict) else []
    scores2 = dna2.get("scores", []) if isinstance(dna2, dict) else []
    out: list[float] = []
    for i in range(len(DNA_AXES)):
        vals = [base[i]]
        if i < len(scores1) and scores1[i] is not None:
            vals.append(float(scores1[i]) * 0.92)
        if i < len(scores2) and scores2[i] is not None:
            vals.append(float(scores2[i]) * 0.92)
        out.append(round(float(np.clip(max(vals), 65.0, 88.0)), 1))
    return out


def _calculate_driving_style_dna(
    tel_df: pd.DataFrame | None,
    corner_distances: list[float] | None = None,
) -> dict | None:
    """Extract the 6-axis Driver Driving Style DNA & Apex Aggression profile from lap telemetry.

    Returns a dictionary containing:
    - ``axes``: dict mapping the 6 axis keys to normalised 0–100 float scores
    - ``axis_labels``: list of 6 display labels in radar order
    - ``scores``: list of 6 float scores (0–100) in radar order
    - ``raw_metrics``: dict of underlying physical telemetry measurements
    - ``overall_dna_score``: mean of the 6 normalised axis scores (0–100)
    - ``archetype``: categorised driving style archetype badge string
    - ``archetype_description``: engineering summary of the driver's signature
    """
    if tel_df is None or not isinstance(tel_df, pd.DataFrame) or tel_df.empty:
        return None
    if "Distance" not in tel_df.columns or "Speed" not in tel_df.columns:
        return None

    try:
        df = tel_df.copy().sort_values("Distance").reset_index(drop=True)
        dist = pd.to_numeric(df["Distance"], errors="coerce").to_numpy(dtype=float)
        speed_kmh = pd.to_numeric(df["Speed"], errors="coerce").to_numpy(dtype=float)
        valid_mask = np.isfinite(dist) & np.isfinite(speed_kmh)
        if valid_mask.sum() < 15:
            return None

        df = df.loc[valid_mask].reset_index(drop=True)
        dist = pd.to_numeric(df["Distance"], errors="coerce").to_numpy(dtype=float)
        speed_kmh = pd.to_numeric(df["Speed"], errors="coerce").to_numpy(dtype=float)
        speed_ms = speed_kmh / 3.6
        n = len(df)

        # Time vector (seconds) — derive from Time/SessionTime or integrate ds / v
        t_sec = None
        for t_col in ("Time", "SessionTime"):
            if t_col in df.columns:
                s_col = df[t_col]
                if hasattr(s_col.dt, "total_seconds"):
                    t_cand = s_col.dt.total_seconds().to_numpy(dtype=float)
                else:
                    t_cand = pd.to_numeric(s_col, errors="coerce").to_numpy(dtype=float)
                if np.isfinite(t_cand).sum() >= n * 0.8:
                    t_sec = t_cand - np.nanmin(t_cand)
                    break

        ds = np.gradient(dist)
        ds = np.where(np.abs(ds) < 1e-3, 1.0, ds)
        if t_sec is None or np.any(~np.isfinite(t_sec)):
            dt_step = np.clip(np.abs(ds) / np.maximum(speed_ms, 5.0), 0.01, 1.0)
            t_sec = np.concatenate([[0.0], np.cumsum(dt_step[1:])])
        dt = np.gradient(t_sec)
        dt = np.where(np.abs(dt) < 1e-3, 0.05, dt)

        # Channels with graceful defaults
        if "Throttle" in df.columns:
            throttle = pd.to_numeric(df["Throttle"], errors="coerce").fillna(0.0).clip(0.0, 100.0).to_numpy(dtype=float)
        else:
            throttle = np.where(np.gradient(speed_ms) > 0, 80.0, 15.0)

        if "Brake" in df.columns:
            brake_raw = df["Brake"]
            if brake_raw.dtype == bool:
                brake = brake_raw.astype(float).to_numpy() * 100.0
            else:
                brake = pd.to_numeric(brake_raw, errors="coerce").fillna(0.0).to_numpy(dtype=float)
                if np.nanmax(brake) <= 1.05:
                    brake = brake * 100.0
        else:
            brake = np.where((np.gradient(speed_ms) / dt) < -4.0, 100.0, 0.0)

        # Longitudinal acceleration (G)
        a_long_ms2 = np.gradient(speed_ms) / dt
        a_long_g = np.clip(a_long_ms2 / 9.80665, -6.5, 4.0)

        # Detect corner apexes
        apex_dists = _detect_corner_apexes(df, corner_distances)
        if not apex_dists:
            # Fallback to 4 quantile-spaced local speed minima across the lap
            q_edges = np.linspace(0, n - 1, 5, dtype=int)
            for q_i in range(4):
                lo, hi = q_edges[q_i], q_edges[q_i + 1]
                if hi > lo + 2:
                    idx_min = lo + int(np.argmin(speed_kmh[lo:hi]))
                    apex_dists.append(float(dist[idx_min]))

        # ── Per-corner analysis for Axes 1, 2, 5, 6 ──────────────────────────────
        trail_brake_dists: list[float] = []
        decel_decay_scores: list[float] = []
        throttle_ramps: list[float] = []
        init_throttle_dists: list[float] = []
        apex_retentions: list[float] = []
        apex_speeds: list[float] = []
        high_speed_apexes: list[float] = []
        high_speed_retentions: list[float] = []

        for c_dist in apex_dists:
            win_idx = np.where((dist >= c_dist - 55.0) & (dist <= c_dist + 55.0))[0]
            if len(win_idx) < 3:
                continue
            apex_idx = int(win_idx[np.argmin(speed_kmh[win_idx])])
            actual_apex_d = float(dist[apex_idx])
            v_apex = float(speed_kmh[apex_idx])

            entry_idx = np.where((dist >= actual_apex_d - 150.0) & (dist <= actual_apex_d))[0]
            exit_idx = np.where((dist >= actual_apex_d) & (dist <= actual_apex_d + 150.0))[0]
            if len(entry_idx) < 3 or len(exit_idx) < 3:
                continue

            v_entry = float(np.max(speed_kmh[entry_idx]))
            if v_entry - v_apex < 8.0:
                continue

            apex_speeds.append(v_apex)
            retention_pct = (v_apex / max(v_entry, 1.0)) * 100.0
            apex_retentions.append(retention_pct)

            if v_entry >= 195.0 and v_apex >= 125.0:
                high_speed_apexes.append(v_apex)
                high_speed_retentions.append(retention_pct)

            # Axis 1: Trail-Braking Modulation in entry window
            entry_brake = brake[entry_idx]
            entry_dist = dist[entry_idx]
            entry_decel = -a_long_g[entry_idx]  # positive during braking
            if np.any(entry_brake > 5.0):
                braking_mask = entry_brake > 5.0
            else:
                braking_mask = entry_decel > 0.65
            if np.any(braking_mask):
                b_dists = entry_dist[braking_mask]
                b_span = float(b_dists[-1] - b_dists[0])
                # Proximity of last braking sample to the apex (0 m = right at apex, 65 m = early release)
                release_gap = max(0.0, actual_apex_d - float(b_dists[-1]))
                proximity_factor = float(np.clip(1.0 - release_gap / 65.0, 0.10, 1.0))
                # Fractional brake modulation in the final 60 m before apex
                near_apex_frac = (entry_dist >= actual_apex_d - 60.0) & (entry_brake >= 8.0) & (entry_brake <= 88.0)
                frac_span = float(entry_dist[near_apex_frac][-1] - entry_dist[near_apex_frac][0]) if np.sum(near_apex_frac) >= 2 else 0.0
                effective_tb_dist = float(b_span * proximity_factor * 0.65 + 0.35 * frac_span)
                trail_brake_dists.append(float(np.clip(effective_tb_dist, 0.0, 95.0)))

                # Deceleration decay smoothness from peak decel to apex, weighted by apex proximity
                pk_rel = int(np.argmax(entry_decel))
                decay_seg = entry_decel[pk_rel:]
                if len(decay_seg) >= 3 and decay_seg[0] > 0.4:
                    ideal_line = np.linspace(decay_seg[0], decay_seg[-1], len(decay_seg))
                    rmse = float(np.sqrt(np.mean((decay_seg - ideal_line) ** 2)))
                    norm_smooth = float(np.clip(1.0 - rmse / max(float(decay_seg[0]), 1.0), 0.0, 1.0))
                    decel_decay_scores.append((0.55 * norm_smooth + 0.45 * proximity_factor) * 100.0)
                else:
                    decel_decay_scores.append(55.0 * proximity_factor)
            else:
                trail_brake_dists.append(8.0)
                decel_decay_scores.append(35.0)

            # Axis 2: Throttle Pick-Up Aggression in exit window
            exit_thr = throttle[exit_idx]
            exit_dist = dist[exit_idx] - actual_apex_d
            commit_pts = exit_dist[exit_thr >= 25.0]
            init_d = float(commit_pts[0]) if len(commit_pts) > 0 else float(exit_dist[-1])
            init_throttle_dists.append(float(np.clip(init_d, 0.0, 120.0)))

            full_pts = exit_dist[exit_thr >= 95.0]
            if len(full_pts) > 0 and full_pts[0] > 1.0:
                ramp = float((95.0 - exit_thr[0]) / max(float(full_pts[0]), 5.0))
            else:
                span_d = max(float(exit_dist[-1] - exit_dist[0]), 10.0)
                ramp = float(max(0.0, float(np.max(exit_thr) - exit_thr[0])) / span_d)
            throttle_ramps.append(float(np.clip(ramp, 0.05, 4.5)))

        mean_tb_dist = float(np.mean(trail_brake_dists)) if trail_brake_dists else 18.0
        mean_decel_smooth = float(np.mean(decel_decay_scores)) if decel_decay_scores else 50.0
        trail_braking_score = float(
            np.clip(0.65 * (mean_tb_dist / 78.0 * 100.0) + 0.35 * mean_decel_smooth, 5.0, 99.0)
        )

        mean_ramp = float(np.mean(throttle_ramps)) if throttle_ramps else 0.75
        mean_init_d = float(np.mean(init_throttle_dists)) if init_throttle_dists else 30.0
        ramp_norm = float(np.clip((mean_ramp - 0.15) / 1.65 * 100.0, 0.0, 100.0))
        commit_norm = float(np.clip((1.0 - mean_init_d / 70.0) * 100.0, 0.0, 100.0))
        throttle_aggression_score = float(np.clip(0.58 * ramp_norm + 0.42 * commit_norm, 5.0, 99.0))

        # ── Axis 3: Steering Smoothness Index (direct Steering or X/Y trajectory fallback) ──
        steering_source = "trajectory"
        has_steering_col = False
        if "Steering" in df.columns:
            steer_vals = pd.to_numeric(df["Steering"], errors="coerce").to_numpy(dtype=float)
            if np.isfinite(steer_vals).sum() >= n * 0.7 and np.nanmax(np.abs(steer_vals)) > 0.5:
                has_steering_col = True

        if has_steering_col:
            steering_source = "steering"
            steer_vals = pd.Series(steer_vals).interpolate(limit_direction="both").fillna(0.0).to_numpy(dtype=float)
            steer_vel = np.gradient(steer_vals) / dt
            steering_vel_std = float(np.nanstd(steer_vel))
            # Count counter-steer micro-corrections (sign reversals in steering rate above noise threshold)
            active_rate = steer_vel[np.abs(steer_vel) > 12.0]
            if len(active_rate) >= 3:
                signs = np.sign(active_rate)
                micro_corrections = int(np.sum(signs[1:] != signs[:-1]))
            else:
                micro_corrections = 0
            lap_km = max((float(dist[-1]) - float(dist[0])) / 1000.0, 1.0)
            corr_per_km = micro_corrections / lap_km
            vel_term = float(np.clip(100.0 - (steering_vel_std - 18.0) * 1.15, 5.0, 99.0))
            corr_term = float(np.clip(100.0 - corr_per_km * 3.8, 5.0, 99.0))
            steering_smoothness_score = float(np.clip(0.60 * vel_term + 0.40 * corr_term, 5.0, 99.0))
        elif "X" in df.columns and "Y" in df.columns:
            x_arr = pd.to_numeric(df["X"], errors="coerce").interpolate(limit_direction="both").to_numpy(dtype=float)
            y_arr = pd.to_numeric(df["Y"], errors="coerce").interpolate(limit_direction="both").to_numpy(dtype=float)
            if np.isfinite(x_arr).sum() >= n * 0.7 and np.isfinite(y_arr).sum() >= n * 0.7:
                dx = np.gradient(x_arr)
                dy = np.gradient(y_arr)
                heading = np.unwrap(np.arctan2(dy, dx))
                yaw_rate_deg = np.degrees(np.gradient(heading) / dt)
                yaw_rate_deg = np.clip(yaw_rate_deg, -120.0, 120.0)
                yaw_accel = np.gradient(yaw_rate_deg) / dt
                steering_vel_std = float(np.nanstd(yaw_rate_deg))
                active_yaw_acc = yaw_accel[np.abs(yaw_accel) > 25.0]
                if len(active_yaw_acc) >= 3:
                    signs = np.sign(active_yaw_acc)
                    micro_corrections = int(np.sum(signs[1:] != signs[:-1]))
                else:
                    micro_corrections = 0
                lap_km = max((float(dist[-1]) - float(dist[0])) / 1000.0, 1.0)
                corr_per_km = micro_corrections / lap_km
                vel_term = float(np.clip(100.0 - (steering_vel_std - 12.0) * 1.6, 10.0, 98.0))
                corr_term = float(np.clip(100.0 - corr_per_km * 2.5, 10.0, 98.0))
                steering_smoothness_score = float(np.clip(0.55 * vel_term + 0.45 * corr_term, 8.0, 98.0))
            else:
                steering_vel_std = float(np.nanstd(np.gradient(a_long_g) / dt))
                micro_corrections = int(np.sum(np.abs(np.diff(np.sign(a_long_g))) > 0))
                steering_smoothness_score = float(np.clip(85.0 - steering_vel_std * 4.5, 15.0, 95.0))
        else:
            jerk = np.gradient(a_long_g) / dt
            steering_vel_std = float(np.nanstd(jerk))
            micro_corrections = int(np.sum(np.abs(np.diff(np.sign(jerk))) > 0) // 4)
            steering_smoothness_score = float(np.clip(88.0 - steering_vel_std * 5.0, 15.0, 95.0))

        # ── Axis 4: Gear Shift RPM Exploitation ──────────────────────────────────
        gear_col = "nGear" if "nGear" in df.columns else ("Gear" if "Gear" in df.columns else None)
        has_rpm = "RPM" in df.columns and pd.to_numeric(df["RPM"], errors="coerce").notna().sum() >= 5
        if has_rpm:
            rpm_arr = pd.to_numeric(df["RPM"], errors="coerce").ffill().bfill().fillna(0.0).to_numpy(dtype=float)
            upshift_rpms: list[float] = []
            if gear_col is not None:
                gears = pd.to_numeric(df[gear_col], errors="coerce").ffill().bfill().fillna(0).to_numpy(dtype=int)
                for idx_g in range(1, n):
                    if gears[idx_g] > gears[idx_g - 1] and gears[idx_g - 1] >= 1 and ( gears[idx_g] - gears[idx_g - 1] ) <= 2:
                        lo_r = max(0, idx_g - 3)
                        upshift_rpms.append(float(np.max(rpm_arr[lo_r:idx_g + 1])))
            if not upshift_rpms:
                full_thr_rpm = rpm_arr[throttle >= 75.0]
                if len(full_thr_rpm) >= 3:
                    upshift_rpms = [float(np.percentile(full_thr_rpm, p)) for p in (75, 85, 92, 96)]
                else:
                    upshift_rpms = [float(np.percentile(rpm_arr, 90))]

            upshift_arr = np.asarray(upshift_rpms, dtype=float)
            mean_upshift_rpm = float(np.mean(upshift_arr))
            redline_upshift_pct = float(np.mean(upshift_arr >= 11550.0) * 100.0)
            short_shift_pct = float(np.mean(upshift_arr < 10950.0) * 100.0)
            rpm_level_score = float(np.clip((mean_upshift_rpm - 10100.0) / (12350.0 - 10100.0) * 100.0, 0.0, 100.0))
            rpm_exploitation_score = float(
                np.clip(0.55 * rpm_level_score + 0.45 * redline_upshift_pct - 0.15 * short_shift_pct, 5.0, 99.0)
            )
        else:
            mean_upshift_rpm = 11400.0
            redline_upshift_pct = 50.0
            short_shift_pct = 15.0
            rpm_exploitation_score = 55.0

        # ── Axis 5: Apex Minimum Speed Commitment ────────────────────────────────
        mean_apex_retention_pct = float(np.mean(apex_retentions)) if apex_retentions else 52.0
        min_apex_speed_kmh = float(np.min(apex_speeds)) if apex_speeds else float(np.min(speed_kmh))
        mean_apex_speed_kmh = float(np.mean(apex_speeds)) if apex_speeds else float(np.percentile(speed_kmh, 25))
        ret_score = float(np.clip((mean_apex_retention_pct - 34.0) / (76.0 - 34.0) * 100.0, 5.0, 99.0))
        spd_score = float(np.clip((mean_apex_speed_kmh - 85.0) / (185.0 - 85.0) * 100.0, 5.0, 99.0))
        apex_commitment_score = float(np.clip(0.62 * ret_score + 0.38 * spd_score, 5.0, 99.0))

        # ── Axis 6: High-Speed Corner Aerodynamic Confidence ─────────────────────
        # Compute lateral G in high-speed segments (Speed >= 180 km/h) when X/Y exist
        lat_g_arr = np.zeros(n, dtype=float)
        if "X" in df.columns and "Y" in df.columns:
            x_c = pd.to_numeric(df["X"], errors="coerce").interpolate(limit_direction="both").to_numpy(dtype=float)
            y_c = pd.to_numeric(df["Y"], errors="coerce").interpolate(limit_direction="both").to_numpy(dtype=float)
            if np.isfinite(x_c).sum() >= n * 0.7 and np.isfinite(y_c).sum() >= n * 0.7:
                dx_c = np.gradient(x_c)
                dy_c = np.gradient(y_c)
                ds_xy = np.hypot(dx_c, dy_c)
                # FastF1 X/Y coordinates are in 1/10th metre (decimetres) on live timing feeds;
                # normalise step size against Distance (m) so curvature is in 1/m.
                scale_xy = float(np.nanmedian(ds_xy / np.maximum(np.abs(ds), 0.5)))
                if scale_xy > 3.5:
                    ds_m = ds_xy / scale_xy
                else:
                    ds_m = np.maximum(ds_xy, np.abs(ds))
                heading_c = np.unwrap(np.arctan2(dy_c, dx_c))
                curvature = np.abs(np.gradient(heading_c) / np.maximum(ds_m, 1.0))
                curvature = np.clip(curvature, 0.0, 0.035)
                lat_g_arr = np.clip((speed_ms ** 2) * curvature / 9.80665, 0.0, 6.2)

        hs_mask = speed_kmh >= 180.0
        if np.any(hs_mask) and np.max(lat_g_arr[hs_mask]) > 0.3:
            high_speed_peak_lat_g = float(np.percentile(lat_g_arr[hs_mask], 95))
        elif np.any(hs_mask):
            # Estimate high-speed combined G from high-speed corner speed retention & throttle commitment
            hs_thr = float(np.mean(throttle[hs_mask]))
            high_speed_peak_lat_g = float(np.clip(2.4 + (hs_thr / 100.0) * 2.1, 1.8, 5.5))
        else:
            high_speed_peak_lat_g = 2.5

        if high_speed_apexes:
            high_speed_apex_kmh = float(np.mean(high_speed_apexes))
            hs_ret = float(np.mean(high_speed_retentions))
        else:
            # Top-quartile fastest corners on slower tracks
            sorted_apx = sorted(apex_speeds, reverse=True)
            top_k = sorted_apx[: max(1, len(sorted_apx) // 2)] if sorted_apx else [float(np.percentile(speed_kmh, 60))]
            high_speed_apex_kmh = float(np.mean(top_k))
            hs_ret = mean_apex_retention_pct

        g_score = float(np.clip((high_speed_peak_lat_g - 1.8) / (5.2 - 1.8) * 100.0, 5.0, 99.0))
        hs_spd_score = float(np.clip((high_speed_apex_kmh - 135.0) / (245.0 - 135.0) * 100.0, 5.0, 99.0))
        hs_ret_score = float(np.clip((hs_ret - 45.0) / (85.0 - 45.0) * 100.0, 5.0, 99.0))
        aero_confidence_score = float(np.clip(0.42 * g_score + 0.33 * hs_spd_score + 0.25 * hs_ret_score, 5.0, 99.0))

        axes = {
            "trail_braking": round(trail_braking_score, 1),
            "throttle_aggression": round(throttle_aggression_score, 1),
            "steering_smoothness": round(steering_smoothness_score, 1),
            "rpm_exploitation": round(rpm_exploitation_score, 1),
            "apex_commitment": round(apex_commitment_score, 1),
            "aero_confidence": round(aero_confidence_score, 1),
        }
        scores = [axes[k] for k, _ in DNA_AXES]
        axis_labels = [lbl for _, lbl in DNA_AXES]
        overall_dna_score = round(float(np.mean(scores)), 1)
        archetype, archetype_description = _classify_driving_style(axes)

        return {
            "axes": axes,
            "axis_labels": axis_labels,
            "scores": scores,
            "overall_dna_score": overall_dna_score,
            "archetype": archetype,
            "archetype_description": archetype_description,
            "raw_metrics": {
                "mean_trail_brake_dist_m": round(mean_tb_dist, 1),
                "decel_decay_smoothness": round(mean_decel_smooth, 1),
                "mean_throttle_ramp_pct_m": round(mean_ramp, 2),
                "mean_init_throttle_dist_m": round(mean_init_d, 1),
                "steering_vel_std": round(steering_vel_std, 2),
                "micro_corrections": int(micro_corrections),
                "steering_source": steering_source,
                "mean_upshift_rpm": round(mean_upshift_rpm, 0),
                "redline_upshift_pct": round(redline_upshift_pct, 1),
                "short_shift_pct": round(short_shift_pct, 1),
                "mean_apex_retention_pct": round(mean_apex_retention_pct, 1),
                "mean_apex_speed_kmh": round(mean_apex_speed_kmh, 1),
                "min_apex_speed_kmh": round(min_apex_speed_kmh, 1),
                "high_speed_peak_lat_g": round(high_speed_peak_lat_g, 2),
                "high_speed_apex_kmh": round(high_speed_apex_kmh, 1),
                "corners_analysed": int(len(apex_speeds)),
            },
        }
    except Exception:
        return None



# ── Corner Geometry & Minimum-Radius Apex Trajectory Curvature (#198) ────────
# CHANGE (#198): new pure helpers that turn a lap's X/Y position trace into an
# instantaneous radius-of-curvature profile and per-corner apex geometry.
#   1. _resample_xy_path   — X/Y → metres, resampled on a uniform arc-length grid
#   2. _path_curvature     — signed κ(s) = (x'y'' − y'x'') / (x'² + y'²)^(3/2)
#   3. _build_corner_geometry — geometric apex (min R) per corner vs the official
#      corner marker: apex offset (m), early/late shift along the lap, apex speed
#   4. _compare_corner_lines  — Compare Mode deltas between two drivers' lines
# ── Review notes (#198) ──
# • Position data arrives at ~4 Hz, so raw samples are ~7 m apart in a hairpin
#   but ~20 m apart at 290 km/h, and the linear segments between them put kinks
#   into the path. The path is resampled every 2 m and differentiated with a
#   Savitzky-Golay filter (cubic), whose window scales with speed: ~1.1 s of
#   travel, at least 30 m. A fixed 30 m window gave impossible 11-22 g corners on
#   real Silverstone/Jeddah laps; a fixed 70 m one blurred hairpins. Checked on
#   cached 2026 Silverstone/Miami and 2025 Jeddah race laps: the Loop reads ~20 m
#   at 82 km/h and every Silverstone/Miami apex stays under 6 g.
# • Very fast direction changes (e.g. Jeddah T7-T8 at 250 km/h) still read too
#   tight because the sample spacing cannot resolve them. Corners whose implied
#   lateral load v²/R exceeds GEOM_MAX_PLAUSIBLE_G are flagged low_confidence.
# • FastF1 X/Y are in 1/10 m. When the frame also carries Distance (merged
#   telemetry from lap.get_telemetry()), the scale is calibrated from it instead,
#   which also covers feeds whose units differ.
# • The "official apex" is the corner-number marker from circuit_info. Markers sit
#   near, not exactly on, the racing line, so apex offsets of a few metres are
#   normal and are best read as relative values (driver vs driver, lap vs lap).
# • There is no track-edge data, so absolute entry width / exit run-off usage cannot
#   be measured. Compare Mode reports the lateral offset between the two lines at
#   entry, apex and exit instead (positive = Driver 2 is further to the inside).
# • In the zero-auth fallback, positions may be interpolated from one reference
#   lap, so every driver then shares the same line and the Compare deltas read ~0.

GEOM_GRID_STEP_M = 2.0
GEOM_SMOOTH_WINDOW_M = 30.0   # minimum window; used alone when Speed is missing
GEOM_SMOOTH_SECONDS = 1.1     # adaptive window = this much travel at the local speed
GEOM_WINDOWS_M = (30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0, 110.0, 130.0)
GEOM_MAX_PLAUSIBLE_G = 6.5
GEOM_APEX_SEARCH_M = 80.0
GEOM_ENTRY_EXIT_M = 60.0
GEOM_MAX_RADIUS_M = 1000.0
GEOM_CORNER_MAX_RADIUS_M = 400.0
_FASTF1_XY_SCALE = 0.1  # FastF1 X/Y units are 1/10 m


def _xy_scale(tel_df: pd.DataFrame, raw_len: float) -> float:
    """Metres per X/Y unit, calibrated from Distance when the frame has it."""
    if "Distance" in tel_df.columns and raw_len > 0:
        d = pd.to_numeric(tel_df["Distance"], errors="coerce").dropna()
        if len(d) > 10:
            ratio = float(d.max() - d.min()) / raw_len
            # only trust the calibration when it lands near a known unit (dm or m)
            if 0.05 <= ratio <= 1.5:
                return ratio
    return _FASTF1_XY_SCALE


def _resample_xy_path(tel_df: pd.DataFrame | None, step_m: float = GEOM_GRID_STEP_M) -> dict | None:
    """Resample a lap's X/Y trace (and Speed) onto a uniform arc-length grid in metres."""
    if tel_df is None or tel_df.empty or not {"X", "Y"}.issubset(tel_df.columns):
        return None
    x = pd.to_numeric(tel_df["X"], errors="coerce").to_numpy(dtype=float)
    y = pd.to_numeric(tel_df["Y"], errors="coerce").to_numpy(dtype=float)
    speed = (pd.to_numeric(tel_df["Speed"], errors="coerce").to_numpy(dtype=float)
             if "Speed" in tel_df.columns else np.full(len(x), np.nan))
    ok = np.isfinite(x) & np.isfinite(y)
    x, y, speed = x[ok], y[ok], speed[ok]
    if len(x) < 20:
        return None

    # raw path length in X/Y units; compared with Distance to find metres per unit
    seg = np.hypot(np.diff(x), np.diff(y))
    raw_len = float(seg.sum())
    if raw_len <= 0:
        return None
    scale = _xy_scale(tel_df, raw_len)

    # drop repeated samples (zero-length segments) so arc length is strictly increasing
    keep = np.concatenate([[True], seg > 0])
    x, y, speed = x[keep] * scale, y[keep] * scale, speed[keep]
    s = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(x), np.diff(y)))])
    if s[-1] < 20 * step_m:
        return None

    # resample on equal 2 m steps: Savitzky-Golay derivatives need uniform spacing
    grid = np.arange(0.0, s[-1], step_m)
    has_speed = np.isfinite(speed)
    speed_i = (np.interp(grid, s[has_speed], speed[has_speed])
               if has_speed.sum() >= 2 else np.full(len(grid), np.nan))
    return {
        "s": grid,
        "x": np.interp(grid, s, x),
        "y": np.interp(grid, s, y),
        "speed": speed_i,
        "scale": scale,
        "step": step_m,
    }


def _path_curvature(x: np.ndarray, y: np.ndarray, step_m: float = GEOM_GRID_STEP_M,
                    window_m: float = GEOM_SMOOTH_WINDOW_M) -> np.ndarray | None:
    """Signed curvature κ (1/m) of a uniformly sampled path; positive = left turn."""
    from scipy.signal import savgol_filter
    win = int(round(window_m / step_m))
    win = max(5, win | 1)  # odd, and long enough for a cubic fit
    if len(x) < win:
        return None
    # smoothed first (x', y') and second (x'', y'') derivatives w.r.t. arc length
    dx = savgol_filter(x, win, 3, deriv=1, delta=step_m)
    dy = savgol_filter(y, win, 3, deriv=1, delta=step_m)
    ddx = savgol_filter(x, win, 3, deriv=2, delta=step_m)
    ddy = savgol_filter(y, win, 3, deriv=2, delta=step_m)
    # κ = (x'y'' − y'x'') / (x'² + y'²)^1.5; sign gives turn direction
    denom = np.power(dx * dx + dy * dy, 1.5)
    with np.errstate(divide="ignore", invalid="ignore"):
        kappa = (dx * ddy - dy * ddx) / denom
    return np.nan_to_num(kappa, nan=0.0, posinf=0.0, neginf=0.0)


def _adaptive_curvature(path: dict) -> np.ndarray | None:
    """Signed curvature with a speed-scaled smoothing window (see review notes)."""
    x, y, step, speed = path["x"], path["y"], path["step"], path["speed"]
    if not np.isfinite(speed).any():
        return _path_curvature(x, y, step, GEOM_SMOOTH_WINDOW_M)
    # Compute curvature once per candidate window (30-130 m), then pick, point by
    # point, the smallest window covering ~1.1 s of travel at the local speed:
    # hairpins keep detail, fast sweeps get enough samples to be smooth.
    wins = np.asarray(GEOM_WINDOWS_M)
    per_win = [_path_curvature(x, y, step, w) for w in wins]
    if per_win[0] is None:
        return None
    # fall back to the widest window that the lap is long enough for
    valid = [k for k in per_win if k is not None]
    ks = np.vstack(valid)
    need = np.nan_to_num(speed / 3.6 * GEOM_SMOOTH_SECONDS, nan=GEOM_SMOOTH_WINDOW_M)
    idx = np.searchsorted(wins[:len(valid)], np.clip(need, wins[0], wins[len(valid) - 1]))
    idx = np.clip(idx, 0, len(valid) - 1)
    return ks[idx, np.arange(ks.shape[1])]


def _radius_from_curvature(kappa: np.ndarray, max_radius: float = GEOM_MAX_RADIUS_M) -> np.ndarray:
    """R = 1/|κ|, capped so straights read as max_radius instead of infinity."""
    with np.errstate(divide="ignore"):
        r = 1.0 / np.abs(kappa)
    return np.clip(np.nan_to_num(r, posinf=max_radius), 1.0, max_radius)


def _auto_corner_indices(radius: np.ndarray, step_m: float) -> list[int]:
    """Find corners as local radius minima tighter than GEOM_CORNER_MAX_RADIUS_M."""
    from scipy.signal import find_peaks
    peaks, _ = find_peaks(-radius, height=-GEOM_CORNER_MAX_RADIUS_M,
                          distance=max(1, int(100.0 / step_m)), prominence=50.0)
    return [int(p) for p in peaks]


def _build_corner_geometry(tel_df: pd.DataFrame | None, corners_df: pd.DataFrame | None = None) -> dict | None:
    """Radius-of-curvature profile and per-corner geometric apex analysis for one lap.

    corners_df is circuit_info.corners (X, Y, Number, Letter in the same units as
    the telemetry). Without it, corners are detected from the radius profile.
    """
    path = _resample_xy_path(tel_df)
    if path is None:
        return None
    step = path["step"]
    kappa = _adaptive_curvature(path)
    if kappa is None:
        return None
    radius = _radius_from_curvature(kappa)
    s, x, y = path["s"], path["x"], path["y"]
    half = max(1, int(GEOM_APEX_SEARCH_M / step))
    # Savitzky-Golay derivatives are unreliable within a window of the lap ends
    edge = min(int(GEOM_SMOOTH_WINDOW_M / step), len(s) // 4)

    # (label, marker index on the path or None, marker x/y or None)
    anchors: list[tuple[str, int | None, tuple[float, float] | None]] = []
    if corners_df is not None and not corners_df.empty and {"X", "Y"}.issubset(corners_df.columns):
        for _, c in corners_df.iterrows():
            cx, cy = pd.to_numeric(c.get("X"), errors="coerce"), pd.to_numeric(c.get("Y"), errors="coerce")
            if not (np.isfinite(cx) and np.isfinite(cy)):
                continue
            # marker to metres, then snap it to the nearest point on this lap's path
            mx, my = float(cx) * path["scale"], float(cy) * path["scale"]
            m_idx = int(np.argmin((x - mx) ** 2 + (y - my) ** 2))
            letter = c.get("Letter") if isinstance(c.get("Letter"), str) else ""
            try:
                label = f"T{int(c.get('Number'))}{letter}"
            except (TypeError, ValueError):
                label = f"T{len(anchors) + 1}"
            anchors.append((label, m_idx, (mx, my)))
    if not anchors:
        anchors = [(f"C{i + 1}", p, None) for i, p in enumerate(_auto_corner_indices(radius, step))]

    corners = []
    for label, m_idx, marker in anchors:
        # search ±80 m around the marker (clear of the unreliable lap ends)
        lo, hi = max(edge, m_idx - half), min(len(s) - edge, m_idx + half + 1)
        if hi <= lo:
            continue
        window = radius[lo:hi]
        min_r = float(window.min())
        # Constant-radius arcs have no single tightest point, so take the middle of
        # the stretch within 5% of the minimum rather than wherever noise dips lowest.
        tight = np.flatnonzero(window <= min_r * 1.05)
        a_idx = lo + int(tight[len(tight) // 2])
        if min_r >= GEOM_MAX_RADIUS_M:
            continue  # marker on a straight / kink with no measurable curvature
        apex_speed = float(path["speed"][a_idx]) if np.isfinite(path["speed"][a_idx]) else None
        # lateral load at the apex: a = v²/R, in g
        lat_g = (apex_speed / 3.6) ** 2 / min_r / 9.81 if apex_speed is not None else None
        rec = {
            "corner": label,
            "apex_idx": a_idx,
            "apex_s": float(s[a_idx]),
            "apex_x": float(x[a_idx]),
            "apex_y": float(y[a_idx]),
            "min_radius_m": min_r,
            "apex_speed_kmh": apex_speed,
            "lateral_g": lat_g,
            # implied cornering load beyond what an F1 car can pull: radius not resolved
            "low_confidence": bool(lat_g is not None and lat_g > GEOM_MAX_PLAUSIBLE_G),
            "direction": "L" if kappa[a_idx] > 0 else "R",
            "marker_x": marker[0] if marker else None,
            "marker_y": marker[1] if marker else None,
            "apex_offset_m": None,
            "apex_shift_m": None,
        }
        if marker:
            rec["apex_offset_m"] = float(np.hypot(x[a_idx] - marker[0], y[a_idx] - marker[1]))
            # positive = geometric apex comes after the marker along the lap (late apex)
            rec["apex_shift_m"] = float(s[a_idx] - s[m_idx])
        corners.append(rec)

    # headline "tightest corner" ignores low-confidence corners unless all are
    offsets = [c["apex_offset_m"] for c in corners if c["apex_offset_m"] is not None]
    trusted = [c for c in corners if not c["low_confidence"]] or corners
    tightest = min(trusted, key=lambda c: c["min_radius_m"]) if trusted else None
    return {
        "s": s, "x": x, "y": y, "radius": radius, "kappa": kappa, "speed": path["speed"],
        "corners": corners,
        "summary": {
            "corners_analysed": len(corners),
            "tightest_corner": tightest["corner"] if tightest else None,
            "tightest_radius_m": tightest["min_radius_m"] if tightest else None,
            "mean_apex_offset_m": float(np.mean(offsets)) if offsets else None,
            "marker_source": "circuit" if any(c["marker_x"] is not None for c in corners) else "auto",
            "low_confidence_corners": sum(c["low_confidence"] for c in corners),
        },
    }


def _lateral_offset(geo_ref: dict, idx: int, geo_other: dict) -> float:
    """Signed distance from geo_ref's point idx to the nearest point of geo_other,
    measured along geo_ref's inward normal (positive = other line is more inside)."""
    x, y = geo_ref["x"], geo_ref["y"]
    i0, i1 = max(0, idx - 1), min(len(x) - 1, idx + 1)
    tx, ty = x[i1] - x[i0], y[i1] - y[i0]
    norm = float(np.hypot(tx, ty)) or 1.0
    nx, ny = -ty / norm, tx / norm  # left-hand normal
    # nearest point of the other line, projected onto the normal = sideways gap
    ox, oy = geo_other["x"], geo_other["y"]
    j = int(np.argmin((ox - x[idx]) ** 2 + (oy - y[idx]) ** 2))
    lateral = (ox[j] - x[idx]) * nx + (oy[j] - y[idx]) * ny
    # the inside of a left turn is the left side; of a right turn, the right side
    turn = 1.0 if geo_ref["kappa"][idx] >= 0 else -1.0
    return float(lateral * turn)


def _compare_corner_lines(geo1: dict | None, geo2: dict | None) -> list[dict]:
    """Per-corner line deltas between two laps of the same circuit (matched by corner label)."""
    if not geo1 or not geo2:
        return []
    by_label = {c["corner"]: c for c in geo2["corners"]}
    step = float(geo1["s"][1] - geo1["s"][0]) if len(geo1["s"]) > 1 else GEOM_GRID_STEP_M
    off = int(GEOM_ENTRY_EXIT_M / step)
    n = len(geo1["s"])
    rows = []
    for c1 in geo1["corners"]:
        c2 = by_label.get(c1["corner"])
        if c2 is None:
            continue
        a = c1["apex_idx"]
        rows.append({
            "corner": c1["corner"],
            "apex_distance_m": float(np.hypot(c1["apex_x"] - c2["apex_x"], c1["apex_y"] - c2["apex_y"])),
            "radius_delta_m": c2["min_radius_m"] - c1["min_radius_m"],
            "entry_lateral_m": _lateral_offset(geo1, max(0, a - off), geo2),
            "apex_lateral_m": _lateral_offset(geo1, a, geo2),
            "exit_lateral_m": _lateral_offset(geo1, min(n - 1, a + off), geo2),
        })
    return rows


@st.cache_data(show_spinner=False, ttl=3600)
def _build_corner_geometry_cached(sess_k: str, driver: str, lap_num: int,
                                  tel_df: pd.DataFrame, corners_df: pd.DataFrame | None) -> dict | None:
    """Cached wrapper; sess_k / driver / lap_num only key the cache."""
    return _build_corner_geometry(tel_df, corners_df)


# ═══════════════════════════════════════════════════════════════════════════════
# CHANGE (#199): Micro-Sector Speed Delta & Dominance Streamgraph Timeline
# ═══════════════════════════════════════════════════════════════════════════════
# Two laps are put on a shared distance axis and compared continuously (5 m
# grid) and in 50 m micro-sectors.
#
# - Distance axis: Driver 2's distance is mapped onto Driver 1's (lap length,
#   and both sector lines when sector times exist), so odometer drift from
#   different lines and ~4 Hz integration does not shift later corners. With
#   one global scale the sector gains were up to ~100 ms off the official ones.
# - Time delta: elapsed lap time of each driver interpolated at every grid
#   metre; delta = t2 - t1, so positive means Driver 1 is ahead at that point.
#   Trace ends are anchored to the official lap time (see _monotone_trace):
#   without that, the gap on real laps was 80-120 ms short of the official one.
# - Micro-sector dominance: the driver who spent less time crossing the 50 m
#   bin wins it. Time is used rather than mean speed because mean speed over
#   samples is biased towards the slow end of a bin.
# - Zones: a bin is a corner zone if its centre is within MICRO_CORNER_HALF_M of
#   an official corner marker distance (falls back to "Driver 1 below 95%
#   throttle" without markers), a DRS zone if DRS is open (FastF1/OpenF1 codes
#   10/12/14) for either driver over most of the bin, and a straight otherwise.
# - Sectors: S1/S2 boundaries come from Driver 1's Sector1Time/Sector2Time
#   located on Driver 1's time-distance curve; equal thirds when missing.
#   sector_times_s = (d1 S1, d1 S2[, d2 S1, d2 S2]).
MICRO_SECTOR_M = 50.0
MICRO_GRID_STEP_M = 5.0
MICRO_CORNER_HALF_M = 75.0
MICRO_EVEN_MS = 1.0          # |gain| below this in one bin counts as even
MICRO_DRS_OPEN_MIN = 10      # FastF1 / OpenF1 DRS codes >= 10 mean the flap is open


def _monotone_trace(tel_df: pd.DataFrame, lap_time_s: float | None = None) -> pd.DataFrame | None:
    """Distance-sorted, de-duplicated trace with float Time (s) for interpolation.

    Lap car data starts a sample after the timing line and stops a sample
    before it. When the official lap time is known (and the trace's Time is
    relative to the lap start), both ends are extended at the edge speed to
    t = 0 and t = lap time, so the final gap equals the official lap-time gap.
    """
    if tel_df is None or len(tel_df) < 10 or "Distance" not in tel_df.columns or "Time" not in tel_df.columns:
        return None
    df = pd.DataFrame(tel_df).copy()
    t = df["Time"]
    # "_t" = elapsed seconds as a plain float (FastF1 stores Time as timedelta)
    df["_t"] = t.dt.total_seconds() if pd.api.types.is_timedelta64_dtype(t) else pd.to_numeric(t, errors="coerce")
    df["Distance"] = pd.to_numeric(df["Distance"], errors="coerce")
    df = df.dropna(subset=["Distance", "_t"])
    if len(df) < 10:
        return None
    df = df.sort_values("_t")
    t0 = float(df["_t"].iloc[0])
    # Anchor only when Time really is lap-relative: the first sample must sit
    # within 2 s of the timing line and the last within 2 s of the official lap
    # time. Session-relative or truncated traces fail this and are just zeroed.
    anchored = bool(lap_time_s) and 0.0 <= t0 < 2.0 and float(df["_t"].iloc[-1]) <= lap_time_s < float(df["_t"].iloc[-1]) + 2.0
    if not anchored:
        df["_t"] = df["_t"] - t0
    # Distance must only grow for np.interp: restart at 0 and clamp any
    # backwards steps (sensor noise), then drop repeated distances (car stopped).
    df["Distance"] = np.maximum.accumulate(df["Distance"].to_numpy() - df["Distance"].iloc[0])
    df = df.drop_duplicates(subset="Distance", keep="first")
    # Under 500 m means a partial lap (pit exit, red flag): not comparable.
    if len(df) < 10 or df["Distance"].iloc[-1] < 500:
        return None
    if anchored:
        # Shift the trace forward by the distance covered before the first
        # sample (edge speed x time since the line), then add synthetic points
        # at the line (t = 0, d = 0) and at the finish (t = lap time).
        v = pd.to_numeric(df["Speed"], errors="coerce") / 3.6 if "Speed" in df.columns else pd.Series(np.nan, index=df.index)
        v0 = float(v.iloc[0]) if np.isfinite(v.iloc[0]) else 0.0
        v1 = float(v.iloc[-1]) if np.isfinite(v.iloc[-1]) else 0.0
        lead = v0 * float(df["_t"].iloc[0])
        df["Distance"] = df["Distance"] + lead
        head = df.iloc[[0]].copy(); head["_t"] = 0.0; head["Distance"] = 0.0
        tail = df.iloc[[-1]].copy()
        tail["Distance"] = float(df["Distance"].iloc[-1]) + v1 * (lap_time_s - float(df["_t"].iloc[-1]))
        tail["_t"] = float(lap_time_s)
        df = pd.concat([head, df, tail], ignore_index=True).drop_duplicates(subset="Distance", keep="first")
    return df


def _sector_distances(trace: pd.DataFrame, s1_s: float | None, s2_s: float | None, lap_len: float) -> list[float]:
    """Distances of the S1/S2 boundaries on one trace, or equal thirds."""
    t, d = trace["_t"].to_numpy(), trace["Distance"].to_numpy()
    d = d * (lap_len / d[-1])  # express in the target lap length
    try:
        # The car crosses S1 at elapsed time S1 and S2 at S1 + S2: read off the
        # distance at those times. Sanity check: both inside the trace, in order.
        if s1_s and s2_s and 0 < s1_s < s1_s + s2_s < t[-1]:
            return [float(np.interp(s1_s, t, d)), float(np.interp(s1_s + s2_s, t, d))]
    except Exception:
        pass
    return [lap_len / 3.0, 2.0 * lap_len / 3.0]


def _build_microsector_delta(
    tel1_df: pd.DataFrame,
    tel2_df: pd.DataFrame,
    corners_df: pd.DataFrame | None = None,
    sector_times_s: tuple | None = None,
    bin_m: float = MICRO_SECTOR_M,
    lap_times_s: tuple | None = None,
) -> dict | None:
    """Continuous and 50 m micro-sector speed/time comparison of two laps.

    Returns dict with:
      grid: {dist, speed1, speed2, speed_delta, time_delta_ms, gear1, gear2, throttle1, throttle2, bin_gain_ms}
      bins: list of {idx, start, end, mid, gain_ms, dominant (1|2|0), speed1, speed2, speed_delta, zone, label, sector}
      sectors: list of {sector, start, end, metres1, metres2, metres_even, gain_ms}
      zones: list of {kind ('corner'|'drs'), start, end, label}
      summary: {lap_length_m, final_delta_ms, metres1, metres2, pct1, pct2, biggest_gain1, biggest_gain2, n_bins}
    Positive deltas favour Driver 1.
    """
    # 1. Clean both traces (monotonic distance, float seconds, ends anchored to
    #    the official lap time when it is supplied).
    lt1, lt2 = tuple(lap_times_s)[:2] if lap_times_s and len(lap_times_s) >= 2 else (None, None)
    tr1, tr2 = _monotone_trace(tel1_df, lt1), _monotone_trace(tel2_df, lt2)
    if tr1 is None or tr2 is None or "Speed" not in tr1.columns or "Speed" not in tr2.columns:
        return None
    # 2. Driver 1's lap is the reference: its length L is the x-axis.
    L = float(tr1["Distance"].iloc[-1])
    L2 = float(tr2["Distance"].iloc[-1])
    st_ = tuple(sector_times_s) if sector_times_s else ()
    s1_s, s2_s = (st_[0], st_[1]) if len(st_) >= 2 else (None, None)
    sec_bounds = _sector_distances(tr1, s1_s, s2_s, L)
    d1 = tr1["Distance"].to_numpy()
    d2_raw = tr2["Distance"].to_numpy()
    # Driver 2's distance is mapped piecewise-linearly onto Driver 1's, with
    # knots at both drivers' own sector lines when all four sector times are
    # known, so each sector's gain matches the official sector-time delta.
    knots2, knots1 = [0.0, L2], [0.0, L]  # default: one straight rescale L2 -> L
    if len(st_) >= 4 and st_[2] and st_[3]:
        b2 = _sector_distances(tr2, st_[2], st_[3], L2)
        # equal thirds means a sector time was unusable: keep the single rescale
        if b2 != [L2 / 3.0, 2.0 * L2 / 3.0] and sec_bounds != [L / 3.0, 2.0 * L / 3.0]:
            knots2, knots1 = [0.0, *b2, L2], [0.0, *sec_bounds, L]
    d2 = np.interp(d2_raw, knots2, knots1)

    # 3. Shared 5 m grid (last point exactly at L) that every channel is
    #    resampled onto, so both drivers can be subtracted point by point.
    grid = np.arange(0.0, L + 1e-6, MICRO_GRID_STEP_M)
    if grid[-1] < L:
        grid = np.append(grid, L)

    def _ch(tr, d, col, default=np.nan):
        # continuous channel (speed, throttle): linear interpolation, skipping NaNs
        if col not in tr.columns:
            return np.full(len(grid), default)
        v = pd.to_numeric(tr[col], errors="coerce").astype(float).to_numpy()
        ok = np.isfinite(v)
        if ok.sum() < 2:
            return np.full(len(grid), default)
        return np.interp(grid, d[ok], v[ok])

    def _step(tr, d, col):
        # gear / DRS are discrete: nearest-previous sample, not interpolation
        if col not in tr.columns:
            return np.full(len(grid), np.nan)
        v = pd.to_numeric(tr[col], errors="coerce").astype(float).to_numpy()
        idx = np.clip(np.searchsorted(d, grid, side="right") - 1, 0, len(d) - 1)
        return v[idx]

    # t1/t2 = when each driver reached each grid metre. Their difference is the
    # running gap: t2 > t1 means Driver 2 got there later, so Driver 1 leads.
    t1 = np.interp(grid, d1, tr1["_t"].to_numpy())
    t2 = np.interp(grid, d2, tr2["_t"].to_numpy())
    sp1, sp2 = _ch(tr1, d1, "Speed"), _ch(tr2, d2, "Speed")
    thr1, thr2 = _ch(tr1, d1, "Throttle"), _ch(tr2, d2, "Throttle")
    g1, g2 = _step(tr1, d1, "nGear"), _step(tr2, d2, "nGear")
    drs1, drs2 = _step(tr1, d1, "DRS"), _step(tr2, d2, "DRS")
    time_delta_ms = (t2 - t1) * 1000.0

    sec_edges = [0.0] + sec_bounds + [L]  # [start, S1 line, S2 line, finish]

    def _sector_of(x):
        # sector number (1-3) of a distance; anything past the S2 line is S3
        for k in range(3):
            if x < sec_edges[k + 1] or k == 2:
                return k + 1
        return 3

    # 4. Corner marker distances, rescaled from the reference lap to this lap
    #    length (only shrunk, never stretched), with "T4" / "T9A" style labels.
    c_dist, c_lab = [], []
    if corners_df is not None and len(corners_df) and "Distance" in corners_df.columns:
        cd = pd.to_numeric(corners_df["Distance"], errors="coerce")
        if cd.notna().sum() >= 2:
            ref_len = max(float(cd.max()), 1.0)
            scale = L / ref_len if ref_len > L else 1.0
            for _, row in corners_df.loc[cd.notna()].iterrows():
                c_dist.append(float(row["Distance"]) * scale)
                num = row.get("Number")
                let = row.get("Letter") if isinstance(row.get("Letter"), str) else ""
                c_lab.append(f"T{int(num)}{let}" if pd.notna(num) else "T?")
    c_dist = np.asarray(c_dist)

    # 5. Micro-sector edges.
    # 50 m bins restart at each sector line so no bin straddles two sectors;
    # a short remainder (< 15 m) at a sector end is folded into the bin before.
    edges = [0.0]
    for k in range(3):
        a, b = sec_edges[k], sec_edges[k + 1]
        e = list(np.arange(a, b, bin_m)[1:]) + [b]
        if len(e) > 1 and e[-1] - e[-2] < bin_m * 0.3:
            del e[-2]
        edges += e
    edges = np.round(np.asarray(edges), 6)  # strip float drift from np.arange

    # 6. Score each bin: time each driver took to cross it, the difference
    #    (positive = Driver 1 quicker), the winner, the zone type and mean speeds.
    #    bin_gain_grid copies each bin's gain onto its grid points for the hover.

    bins, bin_gain_grid = [], np.zeros(len(grid))
    for i in range(len(edges) - 1):
        a, b = edges[i], edges[i + 1]
        ta1, tb1 = np.interp([a, b], grid, t1)
        ta2, tb2 = np.interp([a, b], grid, t2)
        gain = ((tb2 - ta2) - (tb1 - ta1)) * 1000.0
        m = (grid >= a) & (grid <= b)
        dom = 0 if abs(gain) < MICRO_EVEN_MS else (1 if gain > 0 else 2)
        mid = 0.5 * (a + b)
        zone, label = "straight", ""
        # corner zone: near an official marker, or (no markers) Driver 1 lifting
        if len(c_dist):
            j = int(np.argmin(np.abs(c_dist - mid)))
            if abs(c_dist[j] - mid) <= MICRO_CORNER_HALF_M:
                zone, label = "corner", c_lab[j]
        elif np.isfinite(thr1[m]).any() and np.nanmean(thr1[m]) < 95:
            zone = "corner"
        # DRS zone: flap open for either driver over more than half the bin
        if zone != "corner":
            open_frac = np.nanmean(((drs1[m] >= MICRO_DRS_OPEN_MIN) | (drs2[m] >= MICRO_DRS_OPEN_MIN)).astype(float))
            if open_frac > 0.5:
                zone = "drs"
        s_a, s_b = float(np.nanmean(sp1[m])), float(np.nanmean(sp2[m]))
        bins.append({
            "idx": i + 1, "start": float(a), "end": float(b), "mid": float(mid),
            "gain_ms": float(gain), "dominant": dom,
            "speed1": s_a, "speed2": s_b, "speed_delta": s_a - s_b,
            "zone": zone, "label": label, "sector": _sector_of(mid),  # mid never sits on a sector line
        })
        bin_gain_grid[m] = gain

    # 7. Merge consecutive corner / DRS bins into shaded zones; back-to-back
    # corners become one band labelled "T10–T14" so labels do not overlap
    zones = []
    for bn in bins:
        if bn["zone"] == "straight":
            continue
        last = zones[-1] if zones else None
        if last and last["kind"] == bn["zone"] and abs(last["end"] - bn["start"]) < 1e-6:
            last["end"] = bn["end"]
            if bn["label"] and bn["label"] not in last["_labels"]:
                last["_labels"].append(bn["label"])
        else:
            zones.append({"kind": bn["zone"], "start": bn["start"], "end": bn["end"],
                          "_labels": [bn["label"]] if bn["label"] else []})
    for z in zones:
        labs = z.pop("_labels")
        if z["kind"] == "drs":
            z["label"] = "DRS"
        else:
            z["label"] = labs[0] if len(labs) == 1 else (f"{labs[0]}–{labs[-1]}" if labs else "")

    # 8. Per-sector tallies: metres won by each driver (sum of bin lengths) and
    #    net time gained. Bin edges include the sector lines, so each sector's
    #    gain_ms is exactly that sector's gap.
    sectors = []
    for k in range(3):
        sb = [bn for bn in bins if bn["sector"] == k + 1]
        w = lambda bn: bn["end"] - bn["start"]
        sectors.append({
            "sector": f"S{k + 1}", "start": sec_edges[k], "end": sec_edges[k + 1],
            "metres1": float(sum(w(bn) for bn in sb if bn["dominant"] == 1)),
            "metres2": float(sum(w(bn) for bn in sb if bn["dominant"] == 2)),
            "metres_even": float(sum(w(bn) for bn in sb if bn["dominant"] == 0)),
            "gain_ms": float(sum(bn["gain_ms"] for bn in sb)),
        })

    # 9. Lap totals and each driver's single best bin (None if they won none).
    m1 = sum(s["metres1"] for s in sectors)
    m2 = sum(s["metres2"] for s in sectors)
    best1 = max(bins, key=lambda bn: bn["gain_ms"])
    best2 = min(bins, key=lambda bn: bn["gain_ms"])
    return {
        "grid": {
            "dist": grid, "speed1": sp1, "speed2": sp2, "speed_delta": sp1 - sp2,
            "time_delta_ms": time_delta_ms, "gear1": g1, "gear2": g2,
            "throttle1": thr1, "throttle2": thr2, "bin_gain_ms": bin_gain_grid,
        },
        "bins": bins,
        "sectors": sectors,
        "sector_bounds": sec_bounds,
        "zones": zones,
        "summary": {
            "lap_length_m": L,
            "final_delta_ms": float(time_delta_ms[-1]),
            "metres1": m1, "metres2": m2,
            "pct1": 100.0 * m1 / L, "pct2": 100.0 * m2 / L,
            "biggest_gain1": best1 if best1["gain_ms"] > 0 else None,
            "biggest_gain2": best2 if best2["gain_ms"] < 0 else None,
            "n_bins": len(bins),
        },
    }


@st.cache_data(show_spinner=False, ttl=3600)
def _build_microsector_delta_cached(cache_key: str, tel1_df: pd.DataFrame, tel2_df: pd.DataFrame,
                                    corners_df: pd.DataFrame | None, sector_times_s: tuple | None,
                                    lap_times_s: tuple | None = None) -> dict | None:
    """Cached wrapper; cache_key only labels the entry (inputs are hashed too)."""
    return _build_microsector_delta(tel1_df, tel2_df, corners_df, sector_times_s, lap_times_s=lap_times_s)


# ── Start Line Reaction Time & Launch Telemetry Acceleration Analyzer (#200) ──
# CHANGE (#200): Dissects standing starts on Lap 1 of Race and Sprint sessions
# (reaction latency from lights out, 0-100/200 km/h splits, clutch bite-point
# RPM drop, wheelspin modulation, Turn 1 braking, and Lap 1 position delta).
#
# Review notes (#200)
# -------------------
# Dissects the standing-start launch phase on Lap 1 of Race and Sprint sessions
# (0 to 200 km/h and into the Turn 1 braking zone).
#
# Why first-crossing interpolation inside the initial launch pull is mandatory:
#   A full Lap 1 speed trace rises to ~250–310 km/h down the main straight,
#   brakes for Turn 1 down to ~70–120 km/h, and rises/falls through every
#   subsequent corner. Passing the whole-lap Speed array into ``np.interp``
#   fails because ``np.interp`` assumes a monotonically increasing x-array and
#   returns late-lap timestamps (15–60 s). ``_interp_first_speed_crossing``
#   scans strictly within the initial launch acceleration pull ``[idx_move,
#   idx_pull_end]`` (prior to Turn 1 braking) and linearly interpolates the
#   exact first crossing of 60, 100 and 200 km/h in both time and distance.
#
# Why reaction time combines clutch-drop RPM decay and speed back-projection:
#   Standard F1 car telemetry is sampled at ~3.7–4.2 Hz (~240 ms intervals),
#   whereas Lap 1 ``LapStartTime`` is anchored to the official FIA lights-out
#   timestamp (``Time == 0`` on Lap 1 telemetry). On the grid before lights
#   out, drivers hold engine speed on the pre-launch limiter plateau
#   (~8,800–11,000 RPM) in 1st gear with the clutch paddle at the bite point
#   (~15–40% throttle). Releasing the clutch paddle loads the engine at
#   -4,500 to -7,000 RPM/s and accelerates the car from 0 km/h ~70–90 ms
#   later. Back-projecting both the initial speed slope ``dv/dt`` to ``v = 0``
#   and the clutch-engagement RPM slope ``d(RPM)/dt`` to the pre-launch RPM
#   plateau recovers sub-sample launch onset ``t_move_s`` and reaction latency
#   ``reaction_time_ms`` (validated on cached 2024 Bahrain GP, 2024 Chinese GP
#   and 2023 Monaco GP: reaction times 210–450 ms, 0–100 km/h in 2.45–2.90 s
#   over 37–42 m, 0–200 km/h in 4.90–5.45 s over 140–158 m).
#
# Guardrails:
#   - Practice and Qualifying sessions have no standing start and are gated out.
#   - Synthetic fallback traces (``Synthetic == True``) and rolling starts
#     (initial speed > 25 km/h with no stationary grid phase) return ``None``
#     so estimated or Safety Car starts are never reported as standing starts.
#   - ``sess.get_circuit_info()`` is wrapped in ``try / except`` so offline
#     runs without cached MultiViewer corner metadata still detect Turn 1
#     braking directly from the telemetry brake / deceleration trace.

LAUNCH_GRID_MAX_S = 10.0
LAUNCH_GRID_STEP_S = 0.05


def _interp_first_speed_crossing(
    spd: np.ndarray,
    t: np.ndarray,
    dist: np.ndarray,
    target_kmh: float,
    i_start: int = 0,
    i_end: int | None = None,
) -> tuple[float | None, float | None]:
    """Return (time_s, dist_m) at the first crossing of ``target_kmh`` in ``[i_start, i_end)``."""
    n = len(spd) if i_end is None else min(len(spd), int(i_end))
    start_idx = max(0, int(i_start))
    if start_idx >= n:
        return None, None
    if spd[start_idx] >= target_kmh:
        return float(t[start_idx]), float(dist[start_idx])
    for k in range( max(1, start_idx + 1), n):
        s0, s1 = float(spd[k - 1]), float(spd[k])
        if s1 >= target_kmh and s0 < target_kmh:
            ds = max(s1 - s0, 1e-6)
            frac = float(np.clip((target_kmh - s0) / ds, 0.0, 1.0))
            t_cross = float(t[k - 1] + frac * (t[k] - t[k - 1]))
            d_cross = float(dist[k - 1] + frac * (dist[k] - dist[k - 1]))
            return t_cross, d_cross
    return None, None


def _analyze_driver_launch(
    tel_df: pd.DataFrame | None,
    driver: str = "",
    grid_pos: int | float | None = None,
    lap1_pos: int | float | None = None,
    lap1_time_s: float | None = None,
    t1_corner_dist_m: float | None = None,
) -> dict | None:
    """Compute standing-start reaction time, 0-100/0-200 km/h acceleration, clutch drop and wheelspin metrics."""
    if tel_df is None or not isinstance(tel_df, pd.DataFrame) or len(tel_df) < 8:
        return None
    if "Synthetic" in tel_df.columns and bool(tel_df["Synthetic"].any()):
        return None
    if "Speed" not in tel_df.columns:
        return None

    # 1. Extract and sanitize time (seconds from Lap 1 start / lights out)
    if "Time" in tel_df.columns:
        t_col = tel_df["Time"]
        if pd.api.types.is_timedelta64_dtype(t_col):
            t_raw = t_col.dt.total_seconds().to_numpy(dtype=float)
        else:
            t_raw = pd.to_numeric(t_col, errors="coerce").to_numpy(dtype=float)
    elif "SessionTime" in tel_df.columns:
        st_col = tel_df["SessionTime"]
        if pd.api.types.is_timedelta64_dtype(st_col):
            t_raw = st_col.dt.total_seconds().to_numpy(dtype=float)
        else:
            t_raw = pd.to_numeric(st_col, errors="coerce").to_numpy(dtype=float)
        if len(t_raw) and np.isfinite(t_raw[0]):
            t_raw = t_raw - float(t_raw[0])
    else:
        return None

    spd = pd.to_numeric(tel_df["Speed"], errors="coerce").to_numpy(dtype=float)
    rpm = (
        pd.to_numeric(tel_df["RPM"], errors="coerce").fillna(0.0).to_numpy(dtype=float)
        if "RPM" in tel_df.columns
        else np.zeros(len(spd), dtype=float)
    )
    thr = (
        pd.to_numeric(tel_df["Throttle"], errors="coerce").fillna(0.0).to_numpy(dtype=float)
        if "Throttle" in tel_df.columns
        else np.zeros(len(spd), dtype=float)
    )
    gear_col = "nGear" if "nGear" in tel_df.columns else ("Gear" if "Gear" in tel_df.columns else None)
    gear = (
        pd.to_numeric(tel_df[gear_col], errors="coerce").fillna(1).to_numpy(dtype=int)
        if gear_col
        else np.ones(len(spd), dtype=int)
    )
    if "Brake" in tel_df.columns:
        brk_raw = tel_df["Brake"]
        if brk_raw.dtype == bool:
            brk = brk_raw.to_numpy(dtype=bool)
        else:
            brk = (pd.to_numeric(brk_raw, errors="coerce").fillna(0.0).to_numpy(dtype=float) > 0.0)
    else:
        brk = np.zeros(len(spd), dtype=bool)

    valid_mask = np.isfinite(t_raw) & np.isfinite(spd)
    if valid_mask.sum() < 8:
        return None
    t_raw = t_raw[valid_mask]
    spd = spd[valid_mask]
    rpm = rpm[valid_mask]
    thr = np.clip(thr[valid_mask], 0.0, 100.0)
    gear = gear[valid_mask]
    brk = brk[valid_mask]

    # Ensure strictly increasing timestamps
    order = np.argsort(t_raw, kind="mergesort")
    t_raw = t_raw[order]
    spd = spd[order]
    rpm = rpm[order]
    thr = thr[order]
    gear = gear[order]
    brk = brk[order]

    keep = np.concatenate([[True], np.diff(t_raw) > 1e-4])
    t_raw = t_raw[keep]
    spd = spd[keep]
    rpm = rpm[keep]
    thr = thr[keep]
    gear = gear[keep]
    brk = brk[keep]
    if len(t_raw) < 8:
        return None

    if "Distance" in tel_df.columns:
        dist_raw = pd.to_numeric(tel_df["Distance"], errors="coerce").to_numpy(dtype=float)[valid_mask][order][keep]
        if not np.isfinite(dist_raw).all():
            dt_step = np.diff(t_raw, prepend=t_raw[0])
            dist_raw = np.cumsum((spd / 3.6) * dt_step)
    else:
        dt_step = np.diff(t_raw, prepend=t_raw[0])
        dist_raw = np.cumsum((spd / 3.6) * dt_step)

    # 2. Verify standing-start signature (car must start from rest / near-rest <= 25 km/h)
    # Rolling / Safety Car starts begin > 50 km/h and are rejected so they never skew launch metrics.
    early_mask = t_raw <= (t_raw[0] + 6.0)
    if not early_mask.any() or float(np.nanmin(spd[early_mask])) > 25.0:
        return None
    if float(np.nanmax(spd)) < 80.0:
        return None

    # 3. Locate launch motion onset (idx_move): first sample > 1.5 km/h that builds into a real launch (> 40 km/h)
    # Requiring >= 40 km/h within 12 samples (~3 s) ignores 1-2 km/h GPS/wheel-speed jitter while waiting on the grid.
    idx_move = None
    for i in range(len(spd)):
        if spd[i] > 1.5 and t_raw[i] <= t_raw[0] + 10.0:
            win_end = min(len(spd), i + 12)
            if float(np.nanmax(spd[i:win_end])) >= 40.0:
                idx_move = i
                break
    if idx_move is None:
        return None

    # Back-project speed ramp to v = 0 for sub-sample motion onset timestamp t_move_s.
    # Floor dv/dt at 18 km/h/s (~0.5 g) so a slow initial sample interval does not push t_move_s too far backward.
    if idx_move > 0 and idx_move + 1 < len(spd):
        dt_mv = max(float(t_raw[idx_move + 1] - t_raw[idx_move]), 0.05)
        dv_dt = max(float(spd[idx_move + 1] - spd[idx_move]) / dt_mv, 18.0)
        t_prev = float(t_raw[idx_move - 1])
        t_curr = float(t_raw[idx_move])
        t_move_s = float(np.clip(t_curr - float(spd[idx_move]) / dv_dt, t_prev, t_curr))
        d_prev = float(dist_raw[idx_move - 1])
        d_move_m = d_prev
    else:
        t_move_s = float(t_raw[idx_move])
        d_move_m = float(dist_raw[idx_move])

    # 4. Pre-launch RPM, clutch-drop RPM decay, and Reaction Time (ms from lights out)
    # Releasing the clutch paddle loads the engine at -3,000 to -7,000 RPM/s ~80 ms before wheel speed rises.
    pre_slice_end = max(idx_move + 1, 2)
    pre_launch_rpm = float(np.nanmax(rpm[:pre_slice_end])) if len(rpm[:pre_slice_end]) else 0.0
    if idx_move > 0 and idx_move + 1 < len(rpm) and pre_launch_rpm > 4000.0:
        i_prev = max(0, idx_move - 1)
        dt_c = max(float(t_raw[idx_move + 1] - t_raw[i_prev]), 0.1)
        drpm_dt = max(float(rpm[i_prev] - rpm[idx_move + 1]) / dt_c, 3000.0)
        t_clutch_s = float(t_raw[i_prev]) - max(0.0, pre_launch_rpm - float(rpm[i_prev])) / drpm_dt
        t_clutch_s = float(np.clip(t_clutch_s, max(0.04, float(t_raw[0])), t_move_s))
    else:
        t_clutch_s = max(0.04, t_move_s - 0.08)

    # Reaction time is referenced to lights out (t = 0 on Lap 1 when stationary phase starts near 0);
    # clamped to [120, 950] ms to bound ~4 Hz sensor quantisation noise.
    lights_out_ref_s = 0.0 if (0.0 <= t_raw[0] <= 1.2 and t_move_s <= 2.5) else float(t_raw[max(0, idx_move - 1)])
    raw_rt_s = 0.5 * ((t_clutch_s - lights_out_ref_s) + max(0.08, (t_move_s - lights_out_ref_s) - 0.08))
    reaction_time_ms = float(np.clip(raw_rt_s * 1000.0, 120.0, 950.0))

    # Shift distance so d = 0 m is the car's starting grid box
    dist_launch = np.maximum(0.0, dist_raw - d_move_m)
    # Launch elapsed time (s) relative to motion onset (clamped >= 0 after idx_move)
    t_launch = t_raw - t_move_s

    # 5. Longitudinal acceleration (G) along the launch window
    v_ms = spd / 3.6
    accel_ms2 = np.gradient(v_ms, t_raw)
    accel_g = accel_ms2 / 9.80665
    if len(accel_g) >= 3:
        accel_g = pd.Series(accel_g).rolling(window=3, center=True, min_periods=1).mean().to_numpy(dtype=float)

    # 6. Identify Turn 1 braking point (end of the initial straight-line launch pull)
    max_search_t = t_move_s + 16.0
    max_search_d = (float(t1_corner_dist_m) + 140.0) if (t1_corner_dist_m and np.isfinite(t1_corner_dist_m) and t1_corner_dist_m > 80.0) else 950.0
    idx_t1_brake = None
    for k in range(idx_move + 2, len(spd)):
        if t_raw[k] > max_search_t or dist_launch[k] > max_search_d:
            break
        # Require the car to have reached at least 110 km/h before detecting Turn 1 braking
        if spd[k] < 95.0 and float(np.nanmax(spd[idx_move:k + 1])) < 110.0:
            continue
        is_braking = bool(brk[k]) and (thr[k] < 65.0 or (k + 1 < len(spd) and spd[k + 1] < spd[k]))
        is_heavy_decel = (accel_g[k] < -1.15) and (thr[k] < 50.0) and (spd[k] > 110.0)
        if is_braking or is_heavy_decel:
            idx_t1_brake = k
            break

    if idx_t1_brake is None:
        # Fallback: peak speed index within the first 12 seconds of launch
        pull_candidates = np.where((t_raw >= t_move_s) & (t_raw <= t_move_s + 12.0))[0]
        if len(pull_candidates):
            idx_t1_brake = int(pull_candidates[int(np.argmax(spd[pull_candidates]))])
        else:
            idx_t1_brake = min(len(spd) - 1, idx_move + 25)

    idx_pull_end = min(len(spd), max(idx_t1_brake + 2, idx_move + 6))
    t1_brake_time_s = float(max(0.0, t_raw[idx_t1_brake] - t_move_s))
    t1_brake_dist_m = float(dist_launch[idx_t1_brake])
    t1_peak_speed_kmh = float(np.nanmax(spd[idx_move:idx_pull_end]))

    # 7. Interpolate 0-60, 0-100, and 0-200 km/h milestones strictly inside the initial launch pull
    # Allow 200 km/h search up to max(idx_pull_end, first 12 s before heavy braking)
    t60_abs, d60 = _interp_first_speed_crossing(spd, t_raw, dist_launch, 60.0, idx_move - 1 if idx_move > 0 else 0, idx_pull_end)
    t100_abs, d100 = _interp_first_speed_crossing(spd, t_raw, dist_launch, 100.0, idx_move - 1 if idx_move > 0 else 0, idx_pull_end)
    t200_abs, d200 = _interp_first_speed_crossing(spd, t_raw, dist_launch, 200.0, idx_move - 1 if idx_move > 0 else 0, idx_pull_end)

    t_0_60_s = float(max(0.4, t60_abs - t_move_s)) if t60_abs is not None else None
    d_0_60_m = float(max(1.0, d60)) if d60 is not None else None
    t_0_100_s = float(max(1.0, t100_abs - t_move_s)) if t100_abs is not None else None
    d_0_100_m = float(max(5.0, d100)) if d100 is not None else None
    t_0_200_s = float(max(2.5, t200_abs - t_move_s)) if t200_abs is not None else None
    d_0_200_m = float(max(30.0, d200)) if d200 is not None else None
    t_100_200_s = (
        float(t_0_200_s - t_0_100_s)
        if (t_0_100_s is not None and t_0_200_s is not None and t_0_200_s > t_0_100_s)
        else None
    )

    # 8. Clutch bite-point modulation, RPM drop, and wheelspin / traction efficiency
    dip_mask = (t_raw >= t_move_s) & (t_raw <= t_move_s + 2.4) & (spd <= 90.0)
    if dip_mask.any() and pre_launch_rpm > 0:
        clutch_dip_rpm = float(np.nanmin(rpm[dip_mask]))
        rpm_drop = float(max(0.0, pre_launch_rpm - clutch_dip_rpm))
    else:
        clutch_dip_rpm = float(rpm[idx_move]) if len(rpm) > idx_move else 0.0
        rpm_drop = 0.0

    bite_mask = (t_raw >= t_move_s - 0.1) & (t_raw <= t_move_s + 1.8) & (spd <= 65.0)
    bite_point_throttle_pct = float(np.nanmean(thr[bite_mask])) if bite_mask.any() else float(thr[idx_move])

    full_thr_time_s = None
    full_thr_dist_m = None
    for k in range(idx_move, idx_pull_end):
        if thr[k] >= 95.0 and spd[k] >= 30.0:
            full_thr_time_s = float(max(0.0, t_raw[k] - t_move_s))
            full_thr_dist_m = float(dist_launch[k])
            break

    pull_accel = accel_g[idx_move:idx_pull_end]
    peak_accel_g = float(np.clip(np.nanmax(pull_accel), 0.2, 2.8)) if len(pull_accel) else 0.0
    mean_0_100_g = float((100.0 / 3.6) / (t_0_100_s * 9.80665)) if (t_0_100_s and t_0_100_s > 0) else 0.0

    # Wheelspin & traction slip evaluation across 1st-3rd gear traction-limited zone (10-175 km/h)
    # Detects: (a) RPM flare where RPM rises disproportionately to wheel speed within a constant gear,
    # and (b) driver throttle modulation hesitations/feathers (>= 3% throttle drop) to catch wheelspin.
    wheelspin_events = 0
    slip_scores = []
    for k in range(max(1, idx_move), idx_pull_end):
        if spd[k] < 10.0 or spd[k] > 185.0:
            continue
        # Same-gear RPM vs speed ratio check
        if gear[k] == gear[k - 1] and gear[k] <= 4 and spd[k - 1] > 18.0 and rpm[k - 1] > 5500.0:
            rel_rpm_rate = (rpm[k] - rpm[k - 1]) / max(rpm[k - 1], 5500.0)
            rel_spd_rate = (spd[k] - spd[k - 1]) / max(spd[k - 1], 18.0)
            excess_flare = rel_rpm_rate - rel_spd_rate
            if excess_flare > 0.06:
                wheelspin_events += 1
                slip_scores.append(min(30.0, excess_flare * 180.0))
        # Throttle feathering / modulation drop before Turn 1 braking
        if k > idx_move + 1 and thr[k - 1] >= 30.0 and (thr[k - 1] - thr[k]) >= 3.0 and not brk[k]:
            wheelspin_events += 1
            slip_scores.append(min(35.0, (thr[k - 1] - thr[k]) * 1.8))
        # High-RPM clutch slip excess in 1st gear
        if gear[k] == 1 and spd[k] < 75.0 and rpm[k] > 4500.0:
            expected_rpm = max(4200.0, (spd[k] / 95.0) * 11200.0)
            if rpm[k] > expected_rpm + 2200.0 and k > idx_move + 1:
                slip_scores.append(min(20.0, (rpm[k] - expected_rpm - 2200.0) / 110.0))

    # Cumulative slip penalty from 4.0% baseline so multiple wheelspin events strictly increase wheelspin_index.
    wheelspin_index = float(np.clip(4.0 + float(np.sum(slip_scores)), 0.0, 100.0))
    traction_efficiency_pct = float(np.clip(100.0 - wheelspin_index, 0.0, 100.0))

    # 9. Build uniform 0.05 s launch time grid [0.0, LAUNCH_GRID_MAX_S] for aligned head-to-head comparison
    grid_t = np.round(np.arange(0.0, LAUNCH_GRID_MAX_S + 1e-6, LAUNCH_GRID_STEP_S), 3)
    # Shift time axis so t = 0.0 s is lights out (when near 0) or motion onset - reaction_time
    t_zero_ref = lights_out_ref_s if (0.0 <= t_move_s - lights_out_ref_s <= 1.2) else max(0.0, t_move_s - reaction_time_ms / 1000.0)
    t_rel_lights = t_raw - t_zero_ref

    grid_spd = np.interp(grid_t, t_rel_lights, spd, left=0.0, right=float(spd[-1]))
    grid_thr = np.interp(grid_t, t_rel_lights, thr, left=float(thr[0]), right=float(thr[-1]))
    grid_rpm = np.interp(grid_t, t_rel_lights, rpm, left=float(rpm[0]), right=float(rpm[-1]))
    grid_dist = np.interp(grid_t, t_rel_lights, dist_launch, left=0.0, right=float(dist_launch[-1]))
    grid_acc = np.interp(grid_t, t_rel_lights, accel_g, left=0.0, right=0.0)
    # Nearest-neighbour interpolation for integer gear and boolean brake
    idx_near = np.clip(np.searchsorted(t_rel_lights, grid_t, side="right") - 1, 0, len(gear) - 1)
    grid_gear = gear[idx_near].astype(int)
    grid_brk = brk[idx_near].astype(bool)

    grid_p = int(grid_pos) if (grid_pos is not None and pd.notna(grid_pos) and float(grid_pos) > 0) else None
    lap1_p = int(lap1_pos) if (lap1_pos is not None and pd.notna(lap1_pos) and float(lap1_pos) > 0) else None
    pos_gained = (grid_p - lap1_p) if (grid_p is not None and lap1_p is not None) else None

    return {
        "driver": str(driver),
        "reaction_time_ms": round(reaction_time_ms, 1),
        "t_move_s": round(float(t_move_s - t_zero_ref), 3),
        "t_0_60_s": round(t_0_60_s, 2) if t_0_60_s is not None else None,
        "d_0_60_m": round(d_0_60_m, 1) if d_0_60_m is not None else None,
        "t_0_100_s": round(t_0_100_s, 2) if t_0_100_s is not None else None,
        "d_0_100_m": round(d_0_100_m, 1) if d_0_100_m is not None else None,
        "t_0_200_s": round(t_0_200_s, 2) if t_0_200_s is not None else None,
        "d_0_200_m": round(d_0_200_m, 1) if d_0_200_m is not None else None,
        "t_100_200_s": round(t_100_200_s, 2) if t_100_200_s is not None else None,
        "pre_launch_rpm": round(pre_launch_rpm, 0),
        "clutch_dip_rpm": round(clutch_dip_rpm, 0),
        "rpm_drop": round(rpm_drop, 0),
        "bite_point_throttle_pct": round(bite_point_throttle_pct, 1),
        "full_throttle_time_s": round(full_thr_time_s, 2) if full_thr_time_s is not None else None,
        "full_throttle_dist_m": round(full_thr_dist_m, 1) if full_thr_dist_m is not None else None,
        "peak_accel_g": round(peak_accel_g, 2),
        "mean_0_100_g": round(mean_0_100_g, 2),
        "wheelspin_events": int(wheelspin_events),
        "wheelspin_index": round(wheelspin_index, 1),
        "traction_efficiency_pct": round(traction_efficiency_pct, 1),
        "t1_brake_time_s": round(t1_brake_time_s, 2),
        "t1_brake_dist_m": round(t1_brake_dist_m, 1),
        "t1_peak_speed_kmh": round(t1_peak_speed_kmh, 1),
        "grid_position": grid_p,
        "lap1_position": lap1_p,
        "positions_gained": pos_gained,
        "lap1_time_s": round(float(lap1_time_s), 3) if (lap1_time_s is not None and pd.notna(lap1_time_s)) else None,
        "trace": {
            "t_s": grid_t,
            "speed_kmh": grid_spd,
            "throttle_pct": grid_thr,
            "rpm": grid_rpm,
            "gear": grid_gear,
            "brake": grid_brk,
            "dist_m": grid_dist,
            "accel_g": grid_acc,
        },
    }


def _extract_driver_lap1_telemetry(_sess_obj, driver: str, allow_network_fetch: bool = True) -> pd.DataFrame | None:
    """Safely fetch Lap 1 car telemetry DataFrame for ``driver`` from ``_sess_obj``."""
    if _sess_obj is None or not driver:
        return None
    try:
        is_free = isinstance(_sess_obj, FreeF1Session)
        if is_free and not allow_network_fetch:
            # Check if already cached in memory
            dnum = str(_sess_obj.get_driver(driver).get("DriverNumber", driver))
            if (dnum, 1) not in getattr(_sess_obj, "_tel_cache", {}) and (driver, 1) not in getattr(_sess_obj, "_tel_cache", {}):
                return None

        laps_obj = getattr(_sess_obj, "laps", None)
        if laps_obj is None or len(laps_obj) == 0:
            return None
        if hasattr(laps_obj, "pick_drivers"):
            dlaps = laps_obj.pick_drivers(driver)
        else:
            dlaps = laps_obj[laps_obj["Driver"] == driver]
        if dlaps is None or len(dlaps) == 0:
            return None
        l1 = dlaps[dlaps["LapNumber"] == 1]
        if l1 is None or len(l1) == 0:
            return None
        lap1_obj = l1.iloc[0]
        tel = lap1_obj.get_car_data().add_distance()
        if tel is None or len(tel) == 0:
            return None
        return pd.DataFrame(tel)
    except Exception:
        return None


@st.cache_data(show_spinner=False, ttl=3600)
def _build_launch_analysis_data(
    sess_k: str,
    laps_df: pd.DataFrame,
    _sess_obj=None,
    driver1: str = "",
    driver2: str | None = None,
    compare: bool = False,
) -> dict | None:
    """Build Lap 1 standing-start launch telemetry profiles and grid launch leaderboard (#200)."""
    if laps_df is None or laps_df.empty or "LapNumber" not in laps_df.columns:
        return None

    l1_df = laps_df[laps_df["LapNumber"] == 1].copy()
    if l1_df.empty:
        return None

    # 1. Extract official GridPosition and Team lookup from session results when available
    grid_map: dict[str, int] = {}
    team_map: dict[str, str] = {}
    if _sess_obj is not None and hasattr(_sess_obj, "results") and _sess_obj.results is not None:
        try:
            res_df = _sess_obj.results
            for _, r in res_df.iterrows():
                abbr = str(r.get("Abbreviation") or r.get("DriverNumber") or "").strip()
                if not abbr:
                    continue
                gp_val = r.get("GridPosition")
                if pd.notna(gp_val) and float(gp_val) > 0:
                    grid_map[abbr] = int(float(gp_val))
                tm_val = r.get("TeamName")
                if pd.notna(tm_val) and str(tm_val).strip():
                    team_map[abbr] = str(tm_val).strip()
        except Exception:
            pass

    # 2. Extract Turn 1 corner distance safely (offline-safe)
    t1_corner_dist_m = None
    if _sess_obj is not None and hasattr(_sess_obj, "get_circuit_info"):
        try:
            c_info = _sess_obj.get_circuit_info()
            if c_info is not None and hasattr(c_info, "corners") and c_info.corners is not None and not c_info.corners.empty:
                c_dists = pd.to_numeric(c_info.corners["Distance"], errors="coerce").dropna()
                if not c_dists.empty:
                    t1_corner_dist_m = float(c_dists.iloc[0])
        except Exception:
            t1_corner_dist_m = None

    # 3. Determine Lap 1 leader time for Gap-at-Lap-1 calculation
    l1_times_s: dict[str, float] = {}
    for _, row in l1_df.iterrows():
        drv = str(row.get("Driver", "")).strip()
        lt = row.get("LapTime")
        if drv and pd.notna(lt):
            try:
                sec = float(lt.total_seconds()) if hasattr(lt, "total_seconds") else float(lt)
                if 40.0 <= sec <= 300.0:
                    l1_times_s[drv] = sec
            except Exception:
                pass
    leader_l1_s = min(l1_times_s.values()) if l1_times_s else None

    # 4. Analyze Lap 1 launch for selected drivers and build the field-wide Lap 1 Launch Leaderboard
    is_free_sess = isinstance(_sess_obj, FreeF1Session)
    target_drivers = {str(driver1).strip()}
    if compare and driver2:
        target_drivers.add(str(driver2).strip())

    driver_launches: dict[str, dict] = {}
    leaderboard_rows: list[dict] = []

    for _, row in l1_df.iterrows():
        drv = str(row.get("Driver", "")).strip()
        if not drv:
            continue
        team = team_map.get(drv) or str(row.get("Team") or "Unknown")
        grid_pos = grid_map.get(drv)
        if grid_pos is None and "GridPosition" in row and pd.notna(row["GridPosition"]) and float(row["GridPosition"]) > 0:
            grid_pos = int(float(row["GridPosition"]))
        lap1_pos = int(float(row["Position"])) if ("Position" in row and pd.notna(row["Position"]) and float(row["Position"]) > 0) else None
        lap1_s = l1_times_s.get(drv)
        gap_l1_s = (lap1_s - leader_l1_s) if (lap1_s is not None and leader_l1_s is not None) else None
        compound = str(row.get("Compound") or "UNKNOWN").upper()

        # Fetch telemetry for target drivers always; for the rest of the grid only when already in memory/cached
        # so live OpenF1 sessions do not stall making 20 sequential car_data + location requests.
        allow_net = (drv in target_drivers) or (not is_free_sess)
        tel_df = _extract_driver_lap1_telemetry(_sess_obj, drv, allow_network_fetch=allow_net)
        launch_info = _analyze_driver_launch(
            tel_df,
            driver=drv,
            grid_pos=grid_pos,
            lap1_pos=lap1_pos,
            lap1_time_s=lap1_s,
            t1_corner_dist_m=t1_corner_dist_m,
        )
        if launch_info is not None:
            driver_launches[drv] = launch_info

        pos_delta = (grid_pos - lap1_pos) if (grid_pos is not None and lap1_pos is not None) else None
        leaderboard_rows.append({
            "driver": drv,
            "team": team,
            "grid_pos": grid_pos,
            "lap1_pos": lap1_pos,
            "pos_delta": pos_delta,
            "compound": compound,
            "lap1_time_s": lap1_s,
            "gap_l1_s": round(gap_l1_s, 3) if gap_l1_s is not None else None,
            "reaction_time_ms": launch_info["reaction_time_ms"] if launch_info else None,
            "t_0_60_s": launch_info["t_0_60_s"] if launch_info else None,
            "t_0_100_s": launch_info["t_0_100_s"] if launch_info else None,
            "d_0_100_m": launch_info["d_0_100_m"] if launch_info else None,
            "t_0_200_s": launch_info["t_0_200_s"] if launch_info else None,
            "d_0_200_m": launch_info["d_0_200_m"] if launch_info else None,
            "t_100_200_s": launch_info["t_100_200_s"] if launch_info else None,
            "pre_launch_rpm": launch_info["pre_launch_rpm"] if launch_info else None,
            "rpm_drop": launch_info["rpm_drop"] if launch_info else None,
            "bite_point_throttle_pct": launch_info["bite_point_throttle_pct"] if launch_info else None,
            "peak_accel_g": launch_info["peak_accel_g"] if launch_info else None,
            "traction_efficiency_pct": launch_info["traction_efficiency_pct"] if launch_info else None,
            "wheelspin_index": launch_info["wheelspin_index"] if launch_info else None,
            "t1_peak_speed_kmh": launch_info["t1_peak_speed_kmh"] if launch_info else None,
            "t1_brake_dist_m": launch_info["t1_brake_dist_m"] if launch_info else None,
        })

    # Sort leaderboard by Lap 1 position, then 0-100 km/h time, then Grid position
    leaderboard_rows.sort(
        key=lambda r: (
            r["lap1_pos"] if r["lap1_pos"] is not None else 99,
            r["t_0_100_s"] if r["t_0_100_s"] is not None else 99.0,
            r["grid_pos"] if r["grid_pos"] is not None else 99,
        )
    )

    # 5. Compute field summary benchmarks
    rt_rows = [r for r in leaderboard_rows if r["reaction_time_ms"] is not None]
    t100_rows = [r for r in leaderboard_rows if r["t_0_100_s"] is not None]
    t200_rows = [r for r in leaderboard_rows if r["t_0_200_s"] is not None]
    gain_rows = [r for r in leaderboard_rows if r["pos_delta"] is not None]

    best_rt = min(rt_rows, key=lambda r: r["reaction_time_ms"]) if rt_rows else None
    best_100 = min(t100_rows, key=lambda r: r["t_0_100_s"]) if t100_rows else None
    best_200 = min(t200_rows, key=lambda r: r["t_0_200_s"]) if t200_rows else None
    best_gain = max(gain_rows, key=lambda r: (r["pos_delta"], -(r["lap1_pos"] or 99))) if gain_rows else None

    d1_launch = driver_launches.get(str(driver1).strip())
    d2_launch = driver_launches.get(str(driver2).strip()) if (compare and driver2) else None

    if d1_launch is None and d2_launch is None and not t100_rows and not gain_rows:
        return None

    return {
        "driver1_launch": d1_launch,
        "driver2_launch": d2_launch,
        "leaderboard": leaderboard_rows,
        "t1_corner_dist_m": t1_corner_dist_m,
        "summary": {
            "best_rt_driver": best_rt["driver"] if best_rt else None,
            "best_rt_ms": best_rt["reaction_time_ms"] if best_rt else None,
            "best_0_100_driver": best_100["driver"] if best_100 else None,
            "best_0_100_s": best_100["t_0_100_s"] if best_100 else None,
            "best_0_200_driver": best_200["driver"] if best_200 else None,
            "best_0_200_s": best_200["t_0_200_s"] if best_200 else None,
            "biggest_gainer_driver": best_gain["driver"] if (best_gain and best_gain["pos_delta"] > 0) else None,
            "biggest_gain_pos": best_gain["pos_delta"] if (best_gain and best_gain["pos_delta"] > 0) else 0,
            "median_0_100_s": round(float(np.median([r["t_0_100_s"] for r in t100_rows])), 2) if t100_rows else None,
            "median_0_200_s": round(float(np.median([r["t_0_200_s"] for r in t200_rows])), 2) if t200_rows else None,
            "median_rt_ms": round(float(np.median([r["reaction_time_ms"] for r in rt_rows])), 0) if rt_rows else None,
        },
    }



# ── Team Radio Timeline (#211) ────────────────────────────────────────────────
# OpenF1's team_radio feed lists every broadcast radio clip of a session: car
# number, a UTC `date` and the URL of an MP3 on F1's public static server.
#
# When was the clip recorded? `date` usually trails the recording: the MP3's file
# name carries its own local clock time, typically 10-60 s earlier, which is
# enough to put a clip on the wrong lap. The file name is not always right
# either: some clips are stamped minutes *after* `date`. So the file-name time is
# used only when it is 0 to RADIO_MAX_LAG_S before `date`; otherwise `date` is
# kept. (Measured on seven 2023-2026 races.)
#
# Which lap? Each clip is placed on its own driver's laps using lap start times.
RADIO_FIRST_YEAR = 2023         # OpenF1 has no team radio before this season
RADIO_MAX_LAG_S = 120.0         # largest believable gap between recording and `date`
RADIO_CONTEXT_S = 180.0         # a clip this soon after an SC / VSC / red flag is tagged with it
RADIO_SETTLED_H = 6.0           # only cache on disk once the session is this many hours old
RADIO_TZ_STEP_S = 1800          # time zones differ from UTC by multiples of 30 minutes
RADIO_FALLBACK_LAP_S = 120.0    # assumed length of a final lap with no lap time


def _utc_naive(value) -> pd.Timestamp:
    """Convert a date string / Timestamp to a timezone-free UTC Timestamp (NaT if unreadable)."""
    ts = pd.to_datetime(value, utc=True, errors="coerce")
    return pd.NaT if pd.isna(ts) else ts.tz_localize(None)


def _radio_recording_times(clips: list[dict]) -> list[pd.Timestamp]:
    """Best estimate of when each clip was recorded (UTC, NaT if it has no usable date)."""
    dates, stamps = [], []
    for c in clips:
        dates.append(_utc_naive(c.get("date")))
        # e.g. ".../VER_3_20260705_150051.mp3" -> 2026-07-05 15:00:51 local time
        m = re.search(r"_(\d{8})_(\d{6})\.mp3$", str(c.get("recording_url") or ""))
        stamps.append(pd.to_datetime("".join(m.groups()), format="%Y%m%d%H%M%S", errors="coerce") if m else pd.NaT)

    gaps = [(d - s).total_seconds() for d, s in zip(dates, stamps) if pd.notna(d) and pd.notna(s)]
    if not gaps:
        return dates
    # The file name is in local time. The typical gap, rounded to a whole time
    # zone step, is the offset from UTC; what is left over is the publishing lag.
    offset_s = round(float(np.median(gaps)) / RADIO_TZ_STEP_S) * RADIO_TZ_STEP_S
    out = []
    for d, s in zip(dates, stamps):
        if pd.notna(d) and pd.notna(s):
            rec = s + pd.Timedelta(seconds=offset_s)
            if 0.0 <= (d - rec).total_seconds() <= RADIO_MAX_LAG_S:
                d = rec
        out.append(d)
    return out


def _driver_lap_windows(laps_df: pd.DataFrame | None, driver: str, t0_utc=None) -> pd.DataFrame | None:
    """One driver's laps as UTC [start, end] windows, sorted by start; None if no lap has a start time."""
    if laps_df is None or laps_df.empty or not {"Driver", "LapNumber"} <= set(laps_df.columns):
        return None
    d = laps_df[laps_df["Driver"].astype(str) == str(driver)]
    if d.empty:
        return None
    start = pd.Series(pd.NaT, index=d.index, dtype="datetime64[ns]")
    if "LapStartDate" in d.columns:
        start = pd.to_datetime(d["LapStartDate"], utc=True, errors="coerce").dt.tz_localize(None).astype("datetime64[ns]")
    # Lap clock + session start fills laps without a calendar start time
    t0 = _utc_naive(t0_utc) if t0_utc is not None else pd.NaT
    if pd.notna(t0) and "LapStartTime" in d.columns:
        start = start.fillna(t0 + pd.to_timedelta(d["LapStartTime"], errors="coerce"))
    dur = pd.to_timedelta(d["LapTime"], errors="coerce") if "LapTime" in d.columns else pd.Series(pd.NaT, index=d.index)
    win = pd.DataFrame({"lap": pd.to_numeric(d["LapNumber"], errors="coerce"), "start": start, "dur": dur})
    win = win.dropna(subset=["lap", "start"]).sort_values(["start", "lap"]).reset_index(drop=True)
    if win.empty:
        return None
    # A lap runs until the next one starts; the last one lasts its own lap time
    win["end"] = win["start"].shift(-1).fillna(win["start"] + win["dur"].fillna(pd.Timedelta(seconds=RADIO_FALLBACK_LAP_S)))
    return win


def _map_utc_to_lap(windows: pd.DataFrame | None, when) -> dict | None:
    """
    Place a UTC moment on a driver's laps.

    Returns `lap` (nearest lap), `phase` ("pre", "lap" or "post"), `x` (lap plus the
    fraction of it completed, e.g. 23.5 = halfway round lap 23) and `label`.
    """
    when = _utc_naive(when)
    if windows is None or windows.empty or pd.isna(when):
        return None
    first, last = windows.iloc[0], windows.iloc[-1]
    if when < first["start"]:
        n = int(first["lap"])
        return {"lap": n, "phase": "pre", "x": n - 0.5, "label": f"Before lap {n}"}
    if when > last["end"]:
        n = int(last["lap"])
        return {"lap": n, "phase": "post", "x": n + 1.5, "label": f"After lap {n}"}
    i = int((windows["start"] <= when).sum()) - 1
    row = windows.iloc[i]
    span = max((row["end"] - row["start"]).total_seconds(), 1.0)
    frac = min(max((when - row["start"]).total_seconds() / span, 0.0), 0.999)
    n = int(row["lap"])
    return {"lap": n, "phase": "lap", "x": n + frac, "label": f"Lap {n}"}


def _radio_event_kind(message: str, flag: str = "") -> str | None:
    """
    Name the race control events worth showing beside radio: the start of a Safety
    Car, Virtual Safety Car or red flag, else None.

    Separate from _build_race_control_messages because that classifier also counts
    endings, and does not recognise the short 2026 wording "VSC DEPLOYED".
    """
    msg, flg = str(message or "").upper().strip(), str(flag or "").upper().strip()
    if flg == "RED" or msg.startswith("RED FLAG"):
        return "RED FLAG"
    if "DEPLOYED" not in msg:
        return None
    if msg.startswith(("VSC", "VIRTUAL SAFETY CAR")):
        return "VIRTUAL SAFETY CAR"
    if msg.startswith("SAFETY CAR"):
        return "SAFETY CAR"
    return None


def _radio_events(rc_df: pd.DataFrame | None, windows: pd.DataFrame | None, t0_utc=None) -> list[dict]:
    """
    SC / VSC / red flag starts in time order, placed on one driver's laps.

    `Time` is a UTC timestamp in FastF1 sessions and time since t0_utc in free-API ones.
    """
    if rc_df is None or rc_df.empty or "Time" not in rc_df.columns:
        return []
    t0 = _utc_naive(t0_utc) if t0_utc is not None else pd.NaT
    events = []
    for _, r in rc_df.iterrows():
        kind = _radio_event_kind(r.get("Message", ""), r.get("Flag", ""))
        t = r["Time"]
        if kind is None or pd.isna(t):
            continue
        utc = t0 + t if isinstance(t, pd.Timedelta) else _utc_naive(t)
        pos = _map_utc_to_lap(windows, utc)
        if pos:
            events.append({"kind": kind, "utc": utc, **pos})
    return sorted(events, key=lambda e: e["utc"])


def _build_team_radio(clips, laps_df: pd.DataFrame | None, rc_df: pd.DataFrame | None = None,
                      t0_utc=None, ref_driver: str | None = None) -> dict:
    """
    Turn raw OpenF1 clips into timeline data.

    Returns {"clips": DataFrame (Driver, utc, lap, phase, x, label, url, context),
    "events": list}. Both are empty when there is nothing to show. Events are placed
    on `ref_driver`'s laps.
    """
    cols = ["Driver", "utc", "lap", "phase", "x", "label", "url", "context"]
    empty = {"clips": pd.DataFrame(columns=cols), "events": []}
    if not isinstance(clips, list) or laps_df is None or laps_df.empty:
        return empty
    if not {"Driver", "DriverNumber"} <= set(laps_df.columns):
        return empty
    # 1. Build a DriverNumber -> Driver abbreviation lookup so OpenF1 clip numbers match session laps
    num_to_drv = {str(n).strip(): str(d) for n, d in
                  laps_df[["DriverNumber", "Driver"]].dropna().drop_duplicates().itertuples(index=False)}

    # 2. Accept only links to F1's own server (the browser will load them), once each
    seen, usable = set(), []
    for c in clips:
        url = str(c.get("recording_url") or "") if isinstance(c, dict) else ""
        if not url.startswith("https://livetiming.formula1.com/") or url in seen:
            continue
        if str(c.get("driver_number")).strip() in num_to_drv:
            seen.add(url)
            usable.append(c)

    # 3. Lazily compute and memoise per-driver [start_utc, end_utc] lap windows
    windows: dict[str, pd.DataFrame | None] = {}

    def _win(drv):
        if drv not in windows:
            windows[drv] = _driver_lap_windows(laps_df, drv, t0_utc)
        return windows[drv]

    # 4. Map each clip's recording timestamp onto its driver's lap and attach nearby SC/VSC/red context
    rows = []
    ref_events = _radio_events(rc_df, _win(ref_driver), t0_utc) if ref_driver else []
    for c, utc in zip(usable, _radio_recording_times(usable)):
        drv = num_to_drv[str(c["driver_number"]).strip()]
        pos = _map_utc_to_lap(_win(drv), utc)
        if pos is None:
            continue
        # The latest SC / VSC / red flag just before the clip gives it context
        ctx = ""
        for e in ref_events:
            ago = (utc - e["utc"]).total_seconds()
            if 0.0 <= ago <= RADIO_CONTEXT_S:
                ctx = f"{ago:.0f} s after {e['kind']}"
        # Race names can hold accents ("São_Paulo"); the player needs a plain-ASCII URL
        rows.append({"Driver": drv, "utc": utc, **pos,
                     "url": quote(c["recording_url"], safe=":/%"), "context": ctx})
    if not rows:
        return {**empty, "events": ref_events}
    df = pd.DataFrame(rows)[cols].sort_values("utc").reset_index(drop=True)
    return {"clips": df, "events": ref_events}


def _resolve_radio_session_key(_sess_obj) -> int | None:
    """OpenF1 session key of a loaded session; FastF1 sessions are matched by start time (within 3 h)."""
    key = getattr(_sess_obj, "session_key", None)
    if key:
        return int(key)
    start = _utc_naive(getattr(_sess_obj, "date", None))
    if pd.isna(start) or start.year < RADIO_FIRST_YEAR:
        return None
    sessions = _free_api_get_json(f"{_OPENF1_BASE}/sessions?year={start.year}")
    best, best_gap = None, 3 * 3600.0
    for s in sessions if isinstance(sessions, list) else []:
        s_start = _utc_naive(s.get("date_start"))
        if pd.isna(s_start) or not s.get("session_key"):
            continue
        gap = abs((s_start - start).total_seconds())
        if gap < best_gap:
            best, best_gap = int(s["session_key"]), gap
    return best


def _fetch_openf1_feed(endpoint: str, sess_k: str, sess_obj) -> list[dict]:
    """
    One OpenF1 per-session feed (team_radio, overtakes, intervals, ...) as a list;
    [] when there is no data or the feed is unreachable.

    Saved to disk only once the session is RADIO_SETTLED_H old, so a list fetched
    mid-race is never frozen; callers add a short memory cache on top.
    """
    try:
        key = _resolve_radio_session_key(sess_obj)
        if key is None:
            return []
        start = _utc_naive(getattr(sess_obj, "date", None))
        if pd.isna(start):
            start = _utc_naive(getattr(sess_obj, "t0_utc", None))
        now = pd.Timestamp.now(tz="UTC").tz_localize(None)
        settled = pd.notna(start) and (now - start).total_seconds() > RADIO_SETTLED_H * 3600
        data = _free_api_get_json(f"{_OPENF1_BASE}/{endpoint}?session_key={key}", use_cache=bool(settled))
        return data if isinstance(data, list) else []
    except Exception as exc:
        logging.debug(f"OpenF1 {endpoint} fetch failed for {sess_k}: {exc}")
        return []


@st.cache_data(show_spinner=False, ttl=600)
def _fetch_team_radio(sess_k: str, _sess_obj) -> list[dict]:
    """
    Raw OpenF1 clips for a session; [] when there are none or the feed is unreachable.

    Saved to disk only once the session is RADIO_SETTLED_H old, so a list fetched
    mid-race is never frozen. The 10-minute memory cache covers the rest.
    """
    return _fetch_openf1_feed("team_radio", sess_k, _sess_obj)


def _load_team_radio(sess_k: str, sess_obj, laps_df: pd.DataFrame, ref_driver: str) -> dict:
    """Fetch a session's clips and build its timeline data (see _build_team_radio)."""
    return _build_team_radio(_fetch_team_radio(sess_k, sess_obj), laps_df,
                             _session_rc_df(sess_obj), _session_t0_utc(sess_obj), ref_driver)


def _session_t0_utc(sess_obj):
    """UTC moment that session clock times (LapStartTime, PitInTime, ...) count from, or None."""
    t0 = getattr(sess_obj, "t0_utc", None)    # free-API sessions
    if t0 is None:
        try:
            t0 = sess_obj.t0_date              # FastF1 raises if the session has no timing data
        except Exception:
            t0 = None
    return t0


def _session_rc_df(sess_obj) -> pd.DataFrame | None:
    """The session's race control messages as a plain DataFrame, or None."""
    try:
        rc = sess_obj.race_control_messages
        return pd.DataFrame(rc) if rc is not None else None
    except Exception:
        return None


# ── Official Overtake Map & Per-Corner Hotspots (#212) ───────────────────────
# OpenF1's `overtakes` feed (Race and Sprint, 2023 onwards) logs every change of
# order between two cars: who passed whom, when (UTC) and the new position. It is
# built from timing data, so a pass is logged when the cars cross a timing loop,
# not at the exact metre where it happened.
#
# The feed also logs swaps that are not passes on track. Every entry is put in one
# of three kinds:
#   - "Pit stop": either car was in the pit lane (pit entry - 5 s to pit exit + 10 s),
#     or retired in the pits.
#   - "Retirement": the car passed did not finish and was on its last lap (slowing
#     or stopped). Lapped cars that took the flag are finishers.
#   - "On track": everything else, the only kind counted as an overtake.
# Two extra tags: "Lap 1" (the start), and "SC restart" (within two laps of a Safety
# Car restart, taken as the first time a car starts a lap after "SAFETY CAR IN THIS LAP").
#
# Where on track? With FastF1 position data (real X/Y with UTC dates), the passing
# car's X/Y at that moment. Without it (free-API sessions), an estimate: the share
# of the lap the car had completed, mapped onto a reference lap's time vs distance.
# The point is then projected onto the reference lap to get its distance, and given
# the official corner nearest in distance (corners are projected the same way, so
# both use one distance scale). Checked on the 2024 British GP: 16 estimated
# points were 4-52 m from OpenF1's recorded car location. In wet or Safety Car laps
# (uneven pace) the estimate can be a few hundred metres out.
#
# Passes cluster where the timing loops are (e.g. ~320 m into a Silverstone lap,
# just after Turn 1), so a "hotspot" is the corner nearest the loop that logged it.
OVERTAKE_PIT_BEFORE_S = 5.0     # a pit swap can be logged just before pit entry ...
OVERTAKE_PIT_AFTER_S = 10.0     # ... and just after pit exit
OVERTAKE_POS_MAX_GAP_S = 2.0    # real X/Y is used only with a sample this close in time
OVERTAKE_DRS_LOOKBACK_S = 3.0   # DRS counts if open at any point in the last 3 s
OVERTAKE_RESTART_LAPS = 2       # passes on the restart lap and the next one are tagged
OVERTAKE_FINISH_WINDOW_S = 300.0  # cars whose last lap ends within 5 min of the final lap finished
OVERTAKE_KINDS = ("On track", "Pit stop", "Retirement")


def _clock_to_utc(values, t0) -> pd.Series:
    """Session clock times (Timedelta) to UTC; values that are already dates pass through."""
    s = pd.Series(values)
    if pd.api.types.is_timedelta64_dtype(s):
        t0 = _utc_naive(t0) if t0 is not None else pd.NaT
        return (t0 + s) if pd.notna(t0) else pd.Series(pd.NaT, index=s.index)
    return pd.to_datetime(s, utc=True, errors="coerce").dt.tz_localize(None)


def _pit_windows(laps_df: pd.DataFrame, t0) -> dict[str, list[tuple]]:
    """Per driver, UTC (start, end) spans from shortly before pit entry to shortly after pit exit."""
    out: dict[str, list[tuple]] = {}
    if not {"PitInTime", "PitOutTime"} <= set(laps_df.columns):
        return out
    for drv, g in laps_df.groupby("Driver"):
        ins = _clock_to_utc(g["PitInTime"], t0).dropna().sort_values().tolist()
        outs = _clock_to_utc(g["PitOutTime"], t0).dropna().sort_values().tolist()
        spans = []
        for t_in in ins:
            after = [t for t in outs if t > t_in]
            # no exit after this entry: the car retired in the pits
            end = after[0] + pd.Timedelta(seconds=OVERTAKE_PIT_AFTER_S) if after else pd.Timestamp.max
            spans.append((t_in - pd.Timedelta(seconds=OVERTAKE_PIT_BEFORE_S), end))
        out[str(drv)] = spans
    return out


def _retirement_starts(laps_df: pd.DataFrame, t0) -> dict[str, pd.Timestamp]:
    """
    For each car that did not finish, the UTC start of its last lap.

    "Did not finish" = its last lap ended more than OVERTAKE_FINISH_WINDOW_S before
    the last lap of anyone, so lapped cars that took the flag still count as finishers.
    """
    windows = {str(d): _driver_lap_windows(g, d, t0) for d, g in laps_df.groupby("Driver")}
    windows = {d: w for d, w in windows.items() if w is not None}
    if not windows:
        return {}
    race_end = max(w["end"].iloc[-1] for w in windows.values())
    cutoff = race_end - pd.Timedelta(seconds=OVERTAKE_FINISH_WINDOW_S)
    return {d: w["start"].iloc[-1] for d, w in windows.items() if w["end"].iloc[-1] < cutoff}


def _sc_restarts(rc_df: pd.DataFrame | None, laps_df: pd.DataFrame, t0) -> list[pd.Timestamp]:
    """UTC times of Safety Car restarts: the first lap start by any car after "SAFETY CAR IN THIS LAP"."""
    if rc_df is None or rc_df.empty or not {"Time", "Message"} <= set(rc_df.columns):
        return []
    rc_utc = _clock_to_utc(rc_df["Time"], t0)
    msgs = list(zip(rc_utc, rc_df["Message"].astype(str).str.upper()))
    calls = sorted(t for t, m in msgs if pd.notna(t) and "SAFETY CAR IN THIS LAP" in m and "VIRTUAL" not in m)
    # CHANGE (#215): a call is cancelled when the Safety Car is deployed again before
    # the next lap starts (2026 British GP, lap 51), so it is not a restart
    deploys = [t for t, m in msgs if pd.notna(t) and m.startswith("SAFETY CAR DEPLOYED")]
    if not calls or "LapStartDate" not in laps_df.columns:
        return []
    # The restart is the leader's next lap start: the earliest start of each lap
    # number. Any car's next start would often be a car at the back of the queue
    # crossing the line seconds after the call (#215)
    starts = pd.to_datetime(laps_df["LapStartDate"], utc=True, errors="coerce").dt.tz_localize(None)
    if "LapNumber" in laps_df.columns:
        starts = starts.groupby(pd.to_numeric(laps_df["LapNumber"], errors="coerce")).min()
    starts = starts.dropna().sort_values()
    restarts = []
    for c in calls:
        later = starts[starts > c]
        if not later.empty and any(c < d <= later.iloc[0] for d in deploys):
            continue
        if not later.empty and (not restarts or later.iloc[0] != restarts[-1]):
            restarts.append(later.iloc[0])
    return restarts


def _classify_overtakes(raw, laps_df: pd.DataFrame | None, t0=None, rc_df: pd.DataFrame | None = None) -> pd.DataFrame:
    """
    Turn raw OpenF1 overtakes into a table: utc, Attacker, Defender, Position, Kind,
    Lap (attacker's lap), LapStart / LapEnd (that lap's UTC window), Lap1, Restart.
    Empty table when there is nothing usable.
    """
    cols = ["utc", "Attacker", "Defender", "Position", "Kind", "Lap", "LapStart", "LapEnd", "Lap1", "Restart"]
    empty = pd.DataFrame(columns=cols)
    if not isinstance(raw, list) or not raw or laps_df is None or laps_df.empty:
        return empty
    if not {"Driver", "DriverNumber", "LapNumber"} <= set(laps_df.columns):
        return empty
    num_to_drv = {str(n).strip(): str(d) for n, d in
                  laps_df[["DriverNumber", "Driver"]].dropna().drop_duplicates().itertuples(index=False)}
    pits = _pit_windows(laps_df, t0)
    dnf = _retirement_starts(laps_df, t0)
    restarts = _sc_restarts(rc_df, laps_df, t0)
    windows = {d: _driver_lap_windows(laps_df, d, t0) for d in set(num_to_drv.values())}

    rows = []
    for r in raw:
        if not isinstance(r, dict):
            continue
        att = num_to_drv.get(str(r.get("overtaking_driver_number")).strip())
        dfn = num_to_drv.get(str(r.get("overtaken_driver_number")).strip())
        utc = _utc_naive(r.get("date"))
        if not att or not dfn or att == dfn or pd.isna(utc):
            continue
        if any(a <= utc <= b for d in (att, dfn) for a, b in pits.get(d, [])):
            kind = "Pit stop"
        elif dfn in dnf and utc >= dnf[dfn]:
            kind = "Retirement"
        else:
            kind = "On track"
        pos = _map_utc_to_lap(windows.get(att), utc)
        lap, lap_start, lap_end = (None, pd.NaT, pd.NaT)
        if pos is not None:
            lap = pos["lap"]
            if pos["phase"] == "lap":
                w = windows[att]
                row = w[w["lap"] == lap].iloc[0]
                lap_start, lap_end = row["start"], row["end"]
        # SC restart: on the attacker's restart lap or the lap after it
        restart = False
        for rs in restarts:
            at_restart = _map_utc_to_lap(windows.get(att), rs)
            if utc >= rs and at_restart and lap is not None and lap < at_restart["lap"] + OVERTAKE_RESTART_LAPS:
                restart = True
        rows.append({"utc": utc, "Attacker": att, "Defender": dfn,
                     "Position": pd.to_numeric(r.get("position"), errors="coerce"), "Kind": kind,
                     "Lap": lap, "LapStart": lap_start, "LapEnd": lap_end,
                     "Lap1": lap == 1, "Restart": restart})
    if not rows:
        return empty
    return pd.DataFrame(rows)[cols].sort_values("utc").reset_index(drop=True)


def _reference_trace(ref_tel: pd.DataFrame | None) -> pd.DataFrame | None:
    """Reference lap as Time (s from lap start), Distance, X, Y, sorted by distance; None if unusable."""
    if ref_tel is None or ref_tel.empty or not {"X", "Y", "Distance"} <= set(ref_tel.columns):
        return None
    t = ref_tel["Time"].dt.total_seconds() if "Time" in ref_tel.columns and pd.api.types.is_timedelta64_dtype(ref_tel["Time"]) else np.nan
    ref = pd.DataFrame({"t": t, "Distance": pd.to_numeric(ref_tel["Distance"], errors="coerce"),
                        "X": pd.to_numeric(ref_tel["X"], errors="coerce"), "Y": pd.to_numeric(ref_tel["Y"], errors="coerce")})
    ref = ref.dropna(subset=["Distance", "X", "Y"]).sort_values("Distance").reset_index(drop=True)
    return ref if len(ref) >= 20 else None


def _project_to_trace(ref: pd.DataFrame, x, y) -> np.ndarray:
    """Distance along the reference lap of the trace point nearest each (x, y)."""
    rx, ry, rd = ref["X"].to_numpy(), ref["Y"].to_numpy(), ref["Distance"].to_numpy()
    x, y = np.atleast_1d(np.asarray(x, dtype=float)), np.atleast_1d(np.asarray(y, dtype=float))
    idx = np.argmin((rx[None, :] - x[:, None]) ** 2 + (ry[None, :] - y[:, None]) ** 2, axis=1)
    return rd[idx]


def _position_at(pos_df: pd.DataFrame | None, utc) -> tuple[float, float] | None:
    """A car's X/Y at a UTC moment from FastF1 position data, if a sample lies within 2 s."""
    if pos_df is None or pos_df.empty or not {"Date", "X", "Y"} <= set(pos_df.columns):
        return None
    d = pos_df.dropna(subset=["Date", "X", "Y"])
    if d.empty:
        return None
    t = pd.to_datetime(d["Date"]).to_numpy(dtype="datetime64[ns]").astype("int64") / 1e9
    q = pd.Timestamp(utc).value / 1e9
    i = int(np.searchsorted(t, q))
    near = [j for j in (i - 1, i) if 0 <= j < len(t)]
    if not near or min(abs(t[j] - q) for j in near) > OVERTAKE_POS_MAX_GAP_S:
        return None
    return float(np.interp(q, t, d["X"].to_numpy())), float(np.interp(q, t, d["Y"].to_numpy()))


def _corner_label(row) -> str:
    """'T4', 'T13A' from a corners row."""
    letter = str(row.get("Letter") or "").strip()
    return f"T{int(row['Number'])}{'' if letter.lower() in ('', 'nan') else letter}"


def _corner_distances(corners_df: pd.DataFrame | None, ref: pd.DataFrame) -> pd.DataFrame:
    """Corners as Label, Distance (on the reference lap), X, Y."""
    if corners_df is None or corners_df.empty or "Number" not in corners_df.columns:
        return pd.DataFrame(columns=["Label", "Distance", "X", "Y"])
    c = corners_df.dropna(subset=["Number"]).copy()
    c["Label"] = [_corner_label(r) for _, r in c.iterrows()]
    if {"X", "Y"} <= set(c.columns) and c[["X", "Y"]].notna().all().all():
        c["Distance"] = _project_to_trace(ref, c["X"], c["Y"])
    elif "Distance" in c.columns:
        # no X/Y: take the corner's own distance and its point on the reference trace
        c["X"] = np.interp(c["Distance"], ref["Distance"], ref["X"])
        c["Y"] = np.interp(c["Distance"], ref["Distance"], ref["Y"])
    else:
        return pd.DataFrame(columns=["Label", "Distance", "X", "Y"])
    return c[["Label", "Distance", "X", "Y"]].reset_index(drop=True)


def _nearest_corner(dist: float, corners: pd.DataFrame, lap_len: float) -> tuple[str | None, float | None]:
    """Nearest corner to a lap distance, wrapping round the start/finish line; returns (label, metres away)."""
    if corners.empty or pd.isna(dist):
        return None, None
    gap = np.abs(corners["Distance"].to_numpy() - dist)
    if lap_len and lap_len > 0:
        gap = np.minimum(gap, lap_len - gap)
    i = int(np.argmin(gap))
    return corners["Label"].iloc[i], float(gap[i])


def _drs_open(car_df: pd.DataFrame | None, utc) -> bool | None:
    """True if the car's DRS was open in the 3 s up to `utc`; None if the car never used DRS in the data."""
    if car_df is None or car_df.empty or not {"Date", "DRS"} <= set(car_df.columns):
        return None
    drs = pd.to_numeric(car_df["DRS"], errors="coerce")
    if not (drs >= MICRO_DRS_OPEN_MIN).any():
        return None    # e.g. 2026, where DRS no longer exists
    dates = pd.to_datetime(car_df["Date"])
    m = (dates >= utc - pd.Timedelta(seconds=OVERTAKE_DRS_LOOKBACK_S)) & (dates <= utc)
    return bool((drs[m] >= MICRO_DRS_OPEN_MIN).any())


def _locate_overtakes(ot: pd.DataFrame, ref_tel: pd.DataFrame | None, corners_df: pd.DataFrame | None = None,
                      pos_data: dict | None = None, car_data: dict | None = None,
                      num_of: dict | None = None) -> dict:
    """
    Add X, Y, Distance, Corner, CornerGap_m, Located ("GPS" / "Estimated" / "") and DRS
    to classified overtakes, and return {"overtakes", "trace", "corners"}.

    `pos_data` / `car_data` are FastF1's per-car-number frames (with Date); `num_of`
    maps driver code to car number.
    """
    ot = ot.copy()
    for c, v in (("X", np.nan), ("Y", np.nan), ("Distance", np.nan), ("Corner", None),
                 ("CornerGap_m", np.nan), ("Located", ""), ("DRS", None)):
        ot[c] = v
    ref = _reference_trace(ref_tel)
    if ref is None:
        return {"overtakes": ot, "trace": None, "corners": pd.DataFrame(columns=["Label", "Distance", "X", "Y"])}
    corners = _corner_distances(corners_df, ref)
    lap_len = float(ref["Distance"].max())
    ref_t = ref.dropna(subset=["t"]).sort_values("t")
    num_of = num_of or {}

    for i, r in ot.iterrows():
        if r["Kind"] != "On track":
            continue
        num = num_of.get(r["Attacker"])
        xy = _position_at(pos_data.get(num) if pos_data and num is not None else None, r["utc"])
        if xy is not None:
            ot.at[i, "X"], ot.at[i, "Y"] = xy
            ot.at[i, "Distance"] = float(_project_to_trace(ref, *xy)[0])
            ot.at[i, "Located"] = "GPS"
        elif pd.notna(r["LapStart"]) and pd.notna(r["LapEnd"]) and len(ref_t) >= 20:
            # Same share of the lap, in time, on the reference lap
            share = (r["utc"] - r["LapStart"]) / (r["LapEnd"] - r["LapStart"])
            d = float(np.interp(share * ref_t["t"].iloc[-1], ref_t["t"], ref_t["Distance"]))
            ot.at[i, "Distance"] = d
            ot.at[i, "X"] = float(np.interp(d, ref["Distance"], ref["X"]))
            ot.at[i, "Y"] = float(np.interp(d, ref["Distance"], ref["Y"]))
            ot.at[i, "Located"] = "Estimated"
        if ot.at[i, "Located"]:
            ot.at[i, "Corner"], ot.at[i, "CornerGap_m"] = _nearest_corner(ot.at[i, "Distance"], corners, lap_len)
        if car_data and num is not None:
            ot.at[i, "DRS"] = _drs_open(car_data.get(num), r["utc"])
    return {"overtakes": ot, "trace": ref, "corners": corners}


def _overtake_tables(ot: pd.DataFrame) -> dict:
    """
    Per-driver tally and corner ranking from located overtakes (on-track passes only).

    drivers: Driver, Made, Suffered, Net, Lap1Made, PitSwapsGained, TopCorner.
    hotspots: Corner, Passes, Drivers (most passes first).
    """
    on = ot[ot["Kind"] == "On track"]
    drivers = sorted(set(ot["Attacker"]) | set(ot["Defender"]))
    rows = []
    for d in drivers:
        made, lost = on[on["Attacker"] == d], on[on["Defender"] == d]
        corners = made["Corner"].dropna()
        rows.append({
            "Driver": d, "Made": len(made), "Suffered": len(lost), "Net": len(made) - len(lost),
            "Lap1Made": int(made["Lap1"].sum()),
            "PitSwapsGained": int(((ot["Kind"] == "Pit stop") & (ot["Attacker"] == d)).sum()),
            "TopCorner": corners.value_counts().index[0] if not corners.empty else None,
        })
    tally = pd.DataFrame(rows, columns=["Driver", "Made", "Suffered", "Net", "Lap1Made", "PitSwapsGained", "TopCorner"])
    tally = tally.sort_values(["Made", "Net"], ascending=False).reset_index(drop=True)
    located = on.dropna(subset=["Corner"])
    hot = (located.groupby("Corner").agg(Passes=("Attacker", "size"), Drivers=("Attacker", "nunique"))
           .reset_index().sort_values(["Passes", "Drivers"], ascending=False).reset_index(drop=True))
    return {"drivers": tally, "hotspots": hot}


@st.cache_data(show_spinner=False, ttl=600)
def _fetch_overtakes(sess_k: str, _sess_obj) -> list[dict]:
    """Raw OpenF1 overtakes for a session; [] when none or unreachable. Disk-cached only once settled (as team radio)."""
    return _fetch_openf1_feed("overtakes", sess_k, _sess_obj)


def _fastf1_frames(sess_obj, attr: str) -> dict | None:
    """FastF1's per-car pos_data / car_data dict, or None (free-API sessions have no real data here)."""
    if isinstance(sess_obj, FreeF1Session):
        return None
    try:
        d = getattr(sess_obj, attr)
        return d if isinstance(d, dict) and d else None
    except Exception:
        return None


@st.cache_data(show_spinner=False, ttl=3600)
def _load_overtakes(sess_k: str, _sess_obj, laps_df: pd.DataFrame, ref_tel: pd.DataFrame | None,
                    corners_df: pd.DataFrame | None) -> dict:
    """
    Fetch, classify and locate a session's overtakes.

    Returns {"overtakes", "trace", "corners", "drivers", "hotspots"}; "overtakes" is
    empty when the feed has nothing. Cached per session key, so the caller should
    put the reference lap in `sess_k`.
    """
    t0 = _session_t0_utc(_sess_obj)
    ot = _classify_overtakes(_fetch_overtakes(sess_k.split("|")[0], _sess_obj), laps_df, t0, _session_rc_df(_sess_obj))
    if ot.empty:
        return {"overtakes": ot, "trace": None, "corners": pd.DataFrame(), "drivers": pd.DataFrame(), "hotspots": pd.DataFrame()}
    num_of = {str(d): str(n).strip() for n, d in
              laps_df[["DriverNumber", "Driver"]].dropna().drop_duplicates().itertuples(index=False)}
    loc = _locate_overtakes(ot, ref_tel, corners_df, _fastf1_frames(_sess_obj, "pos_data"),
                            _fastf1_frames(_sess_obj, "car_data"), num_of)
    return {**loc, **_overtake_tables(loc["overtakes"])}


# ── Battle & DRS Train Detector (#213) ────────────────────────────────────────
# OpenF1's `intervals` feed gives every car's gap to the car ahead in race order
# about every 4 s (the leader never appears; lapped cars show "+1 LAP" as their
# gap to the leader, but still have a numeric interval).
#
# Step 1 — close laps. For each driver and lap: the car ahead is the one a place
# higher at the end of that lap (same lap number). The lap is "close" when at
# least BATTLE_CLOSE_SHARE of its green-flag interval samples are within
# BATTLE_CLOSE_GAP_S (1.0 s, DRS range; not the 0.8 s BATTLE_GAP_S that splits
# Clean / Dirty Air in #157). Samples during Safety Car, VSC or red flag periods,
# or while either car is in the pit lane, are dropped (cars bunch up behind the Safety Car
# and in pit stops without fighting). Time within 1 s is the close share of the
# lap's green-flag time.
# Fallback (no feed, e.g. before 2023): the gap at the end of each lap to the car
# a place ahead, from lap end times; a lap is close if that one gap is within 1 s.
#
# Step 2 — battles. Two cars close on BATTLE_MIN_LAPS or more consecutive laps
# (whichever of them is ahead). Outcome, judged on the lap after the battle:
# "Pass" if the order changed, "Pit stop" if either pitted, "Retirement" or
# "Finish" if one stopped or the race ended, "Safety Car" if a neutral period
# started, else "Gap opened".
#
# Lap 1 is skipped (the standing start leaves every car within a second or two).
#
# Step 3 — DRS trains. On each lap, chains of BATTLE_TRAIN_MIN cars or more where
# each car had a close lap behind the next; the car at the front is the leader.
BATTLE_CLOSE_GAP_S = 1.0    # within this of the car ahead counts as close (DRS range)
BATTLE_CLOSE_SHARE = 0.5    # share of a lap's green samples that must be close
BATTLE_MIN_LAPS = 2         # consecutive close laps that make a battle
BATTLE_TRAIN_MIN = 3        # cars in a chain that make a DRS train
BATTLE_VSC_END_S = 15.0     # a VSC ending still neutralises racing this long after the call
BATTLE_FIRST_LAP = 2        # lap 1 is skipped: the standing start bunches the whole field


def _neutral_periods(rc_df: pd.DataFrame | None, laps_df: pd.DataFrame, t0) -> list[dict]:
    """
    Safety Car, VSC and red flag periods as {"kind": "SC" | "VSC" | "RED", "start", "end"}
    (UTC, in call order). `end` is pd.Timestamp.max when racing never resumed.

    SC: deployed until the restart (first lap start after "SAFETY CAR IN THIS LAP").
    VSC: deployed until "VSC ENDING" + BATTLE_VSC_END_S. Red flag: until the first lap
    start after the pit exit reopens.
    """
    if rc_df is None or rc_df.empty or not {"Time", "Message"} <= set(rc_df.columns):
        return []
    times = _clock_to_utc(rc_df["Time"], t0)
    flags = rc_df["Flag"].astype(str).str.upper() if "Flag" in rc_df.columns else pd.Series("", index=rc_df.index)
    msgs = [(t, str(m).upper().strip(), f) for t, m, f in zip(times, rc_df["Message"], flags) if pd.notna(t)]
    msgs.sort(key=lambda x: x[0])
    restarts = _sc_restarts(rc_df, laps_df, t0)
    out = []
    for i, (t, m, f) in enumerate(msgs):
        later = msgs[i + 1:]
        if m.startswith(("VSC", "VIRTUAL SAFETY CAR")) and "DEPLOYED" in m:
            nxt = next((x for x in later if ("ENDING" in x[1] and x[1].startswith(("VSC", "VIRTUAL")))
                        or x[1].startswith(("SAFETY CAR DEPLOYED", "RED FLAG")) or x[2] == "RED"), None)
            # A VSC turned into a Safety Car or red flag ends when that is called
            end = (pd.Timestamp.max if nxt is None else nxt[0] + pd.Timedelta(seconds=BATTLE_VSC_END_S)
                   if "ENDING" in nxt[1] else nxt[0])
            out.append({"kind": "VSC", "start": t, "end": end})
        elif m.startswith("SAFETY CAR DEPLOYED"):
            end = next((r for r in restarts if r > t), None)
            out.append({"kind": "SC", "start": t, "end": end if end is not None else pd.Timestamp.max})
        elif f == "RED" or m.startswith("RED FLAG"):
            # racing resumes at the first lap start after the pit exit reopens
            reopen = next((x[0] for x in later if "PIT EXIT OPEN" in x[1] or "RESUME" in x[1]), None)
            end = None
            if reopen is not None and "LapStartDate" in laps_df.columns:
                starts = pd.to_datetime(laps_df["LapStartDate"], utc=True, errors="coerce").dt.tz_localize(None)
                after = starts[starts > reopen]
                end = after.min() if not after.empty else None
            out.append({"kind": "RED", "start": t, "end": end if end is not None else pd.Timestamp.max})
    return out


def _neutral_windows(rc_df: pd.DataFrame | None, laps_df: pd.DataFrame, t0) -> list[tuple]:
    """UTC spans with no real racing: Safety Car (deployed to restart), VSC and red flag."""
    return [(p["start"], p["end"]) for p in _neutral_periods(rc_df, laps_df, t0)]


def _in_spans(times: np.ndarray, spans: list[tuple]) -> np.ndarray:
    """Boolean mask: which datetime64 `times` fall inside any (start, end) span."""
    mask = np.zeros(len(times), dtype=bool)
    for a, b in spans:
        a = np.datetime64(a) if a != pd.Timestamp.max else np.datetime64("2262-01-01")
        b = np.datetime64(b) if b != pd.Timestamp.max else np.datetime64("2262-01-01")
        mask |= (times >= a) & (times <= b)
    return mask


def _car_ahead_by_lap(laps_df: pd.DataFrame) -> dict[tuple, str]:
    """(driver, lap) -> the driver one place ahead at the end of that lap (same lap number)."""
    if not {"Driver", "LapNumber", "Position"} <= set(laps_df.columns):
        return {}
    d = laps_df[["Driver", "LapNumber", "Position"]].dropna()
    out = {}
    for lap, g in d.groupby("LapNumber"):
        by_pos = dict(zip(g["Position"].astype(int), g["Driver"].astype(str)))
        for pos, drv in by_pos.items():
            if pos - 1 in by_pos:
                out[(drv, int(lap))] = by_pos[pos - 1]
    return out


def _close_laps_from_intervals(raw, laps_df: pd.DataFrame, t0, rc_df: pd.DataFrame | None = None) -> pd.DataFrame:
    """
    Per driver and lap, from the interval feed: Ahead, Share (close share of green
    samples), Interval (median, s), CloseS (seconds within 1 s), GreenS, Close (bool).
    Empty when the feed has no usable samples.
    """
    cols = ["Driver", "Lap", "Ahead", "Share", "Interval", "CloseS", "GreenS", "Close"]
    if not isinstance(raw, list) or not raw or laps_df is None or laps_df.empty:
        return pd.DataFrame(columns=cols)
    num_to_drv = {str(n).strip(): str(d) for n, d in
                  laps_df[["DriverNumber", "Driver"]].dropna().drop_duplicates().itertuples(index=False)}
    f = pd.DataFrame([r for r in raw if isinstance(r, dict)])
    if f.empty or not {"driver_number", "date", "interval"} <= set(f.columns):
        return pd.DataFrame(columns=cols)
    f["Driver"] = f["driver_number"].astype(str).str.strip().map(num_to_drv)
    f["utc"] = pd.to_datetime(f["date"], utc=True, errors="coerce", format="ISO8601").dt.tz_localize(None)
    f["iv"] = pd.to_numeric(f["interval"], errors="coerce")       # "+1 LAP" strings become NaN
    f = f.dropna(subset=["Driver", "utc", "iv"])
    if f.empty:
        return pd.DataFrame(columns=cols)

    neutral = _neutral_windows(rc_df, laps_df, t0)
    pits = _pit_windows(laps_df, t0)
    ahead_of = _car_ahead_by_lap(laps_df)
    rows = []
    for drv, g in f.groupby("Driver"):
        win = _driver_lap_windows(laps_df, drv, t0)
        if win is None:
            continue
        g = g.sort_values("utc")
        t = g["utc"].to_numpy(dtype="datetime64[ns]")
        # which lap each sample belongs to (-1 = before the first lap)
        idx = np.searchsorted(win["start"].to_numpy(dtype="datetime64[ns]"), t, side="right") - 1
        in_lap = (idx >= 0) & (t <= win["end"].to_numpy(dtype="datetime64[ns]")[np.clip(idx, 0, None)])
        per_lap = pd.Series(idx[in_lap]).value_counts()        # all samples per lap, before filtering
        keep = in_lap & ~_in_spans(t, neutral) & ~_in_spans(t, pits.get(drv, []))
        g = g.assign(li=idx)[keep]
        for li, lg in g.groupby("li"):
            lap = int(win["lap"].iloc[li])
            ahead = ahead_of.get((drv, lap))
            if ahead is None or lap < BATTLE_FIRST_LAP:
                continue
            lt = lg["utc"].to_numpy(dtype="datetime64[ns]")
            lg = lg[~_in_spans(lt, pits.get(ahead, []))]      # the car ahead's pit stop is not a battle
            if len(lg) < 3:
                continue
            share = float((lg["iv"] <= BATTLE_CLOSE_GAP_S).mean())
            # green-flag time on this lap: the lap's length times the share of its samples kept
            green = float((win["end"].iloc[li] - win["start"].iloc[li]).total_seconds()) * len(lg) / max(
                int(per_lap.get(li, len(lg))), 1)
            rows.append({"Driver": drv, "Lap": lap, "Ahead": ahead, "Share": share,
                         "Interval": float(lg["iv"].median()), "CloseS": share * green, "GreenS": green,
                         "Close": share >= BATTLE_CLOSE_SHARE})
    return pd.DataFrame(rows, columns=cols)


def _close_laps_from_lap_ends(laps_df: pd.DataFrame, t0=None, rc_df: pd.DataFrame | None = None) -> pd.DataFrame:
    """Fallback close laps from the gap to the car a place ahead at each lap's end (same columns)."""
    cols = ["Driver", "Lap", "Ahead", "Share", "Interval", "CloseS", "GreenS", "Close"]
    if laps_df is None or laps_df.empty or not {"Driver", "LapNumber", "Position", "Time"} <= set(laps_df.columns):
        return pd.DataFrame(columns=cols)
    gaps = _lap_gaps_to_car_ahead(laps_df)
    ahead_of = _car_ahead_by_lap(laps_df)
    neutral = _neutral_windows(rc_df, laps_df, t0)
    pit = pd.Series(False, index=laps_df.index)
    for c in ("PitInTime", "PitOutTime"):
        if c in laps_df.columns:
            pit |= laps_df[c].notna()
    end_utc = _clock_to_utc(laps_df["Time"], t0) if t0 is not None else pd.Series(pd.NaT, index=laps_df.index)
    rows = []
    for i, r in laps_df.iterrows():
        g, lap = gaps.get(i), r["LapNumber"]
        if pd.isna(g) or pd.isna(lap) or lap < BATTLE_FIRST_LAP or pit.loc[i]:
            continue
        if pd.notna(end_utc.loc[i]) and _in_spans(np.array([np.datetime64(end_utc.loc[i])]), neutral)[0]:
            continue
        ahead = ahead_of.get((str(r["Driver"]), int(lap)))
        if ahead is None:
            continue
        lt = pd.to_timedelta(r.get("LapTime"), errors="coerce")
        green = float(lt.total_seconds()) if pd.notna(lt) else 0.0
        close = float(g) <= BATTLE_CLOSE_GAP_S
        rows.append({"Driver": str(r["Driver"]), "Lap": int(lap), "Ahead": ahead, "Share": float(close),
                     "Interval": float(g), "CloseS": green if close else 0.0, "GreenS": green, "Close": close})
    return pd.DataFrame(rows, columns=cols)


def _detect_battles(close: pd.DataFrame, laps_df: pd.DataFrame, t0=None, rc_df: pd.DataFrame | None = None) -> pd.DataFrame:
    """
    Battles from close laps: Pair (sorted tuple), Start, End (laps), Laps, Ahead (at the
    start), Behind (at the start), Swaps (changes of order during it), Outcome.
    """
    cols = ["Pair", "Start", "End", "Laps", "Ahead", "Behind", "Swaps", "Outcome"]
    if close is None or close.empty:
        return pd.DataFrame(columns=cols)
    c = close[close["Close"]].copy()
    c["Pair"] = [tuple(sorted((a, b))) for a, b in zip(c["Driver"], c["Ahead"])]
    # one row per pair and lap: who was ahead on that lap
    per = c.sort_values("Share", ascending=False).drop_duplicates(["Pair", "Lap"]).sort_values(["Pair", "Lap"])

    order = {}            # (driver, lap) -> position, to judge the order after a battle
    if {"Driver", "LapNumber", "Position"} <= set(laps_df.columns):
        for d, l, p in laps_df[["Driver", "LapNumber", "Position"]].dropna().itertuples(index=False):
            order[(str(d), int(l))] = int(p)
    pit_laps = set()
    for col in ("PitInTime", "PitOutTime"):
        if col in laps_df.columns:
            pit_laps |= {(str(d), int(l)) for d, l in laps_df.loc[laps_df[col].notna(), ["Driver", "LapNumber"]]
                         .dropna().itertuples(index=False)}
    last_lap = {str(d): int(l) for d, l in laps_df.groupby("Driver")["LapNumber"].max().dropna().items()}
    retired = set(_retirement_starts(laps_df, t0)) if t0 is not None else set()
    neutral_laps = set()
    spans = _neutral_windows(rc_df, laps_df, t0)
    if spans and "LapStartDate" in laps_df.columns:
        # a lap is neutral if any SC / VSC / red flag span overlaps it (first car's start to the next lap's)
        st_ = pd.to_datetime(laps_df["LapStartDate"], utc=True, errors="coerce").dt.tz_localize(None)
        starts = st_.groupby(laps_df["LapNumber"]).min().dropna().sort_index()
        ends = starts.shift(-1).fillna(starts.iloc[-1] + pd.Timedelta(seconds=RADIO_FALLBACK_LAP_S)) if len(starts) else starts
        neutral_laps = {int(l) for l, a, b in zip(starts.index, starts, ends)
                        if any(x < b and y > a for x, y in spans)}

    rows = []
    for pair, g in per.groupby("Pair"):
        laps = g["Lap"].tolist()
        aheads = g["Ahead"].tolist()
        run_start = 0
        for k in range(1, len(laps) + 1):
            if k < len(laps) and laps[k] == laps[k - 1] + 1:
                continue
            seg_laps, seg_ahead = laps[run_start:k], aheads[run_start:k]
            run_start = k
            if len(seg_laps) < BATTLE_MIN_LAPS:
                continue
            a0 = seg_ahead[0]
            b0 = pair[0] if pair[1] == a0 else pair[1]
            end = seg_laps[-1]
            swaps = sum(1 for x, y in zip(seg_ahead, seg_ahead[1:]) if x != y)
            nxt = end + 1
            pa, pb = order.get((a0, nxt)), order.get((b0, nxt))
            if pa is not None and pb is not None and pb < pa:
                outcome = "Pass"
            elif any((d, l) in pit_laps for d in pair for l in (end, nxt)):
                outcome = "Pit stop"
            elif any(last_lap.get(d, 0) <= end for d in pair):
                # one car's race ended with the battle: retired, or took the flag
                stopped = [d for d in pair if last_lap.get(d, 0) <= end]
                outcome = "Retirement" if any(d in retired for d in stopped) else "Finish"
            elif nxt in neutral_laps:
                outcome = "Safety Car"
            else:
                outcome = "Gap opened"
            rows.append({"Pair": pair, "Start": seg_laps[0], "End": end, "Laps": len(seg_laps),
                         "Ahead": a0, "Behind": b0, "Swaps": swaps, "Outcome": outcome})
    if not rows:
        return pd.DataFrame(columns=cols)
    return pd.DataFrame(rows, columns=cols).sort_values(["Start", "Pair"]).reset_index(drop=True)


def _detect_trains(close: pd.DataFrame) -> pd.DataFrame:
    """DRS trains per lap: Lap, Leader, Cars (front to back), Length (cars incl. the leader)."""
    cols = ["Lap", "Leader", "Cars", "Length"]
    if close is None or close.empty:
        return pd.DataFrame(columns=cols)
    rows = []
    for lap, g in close[close["Close"]].groupby("Lap"):
        behind = {}                        # car ahead -> car right behind it (close)
        for d, a in zip(g["Driver"], g["Ahead"]):
            behind[a] = d
        followers = set(behind.values())
        for head in behind:
            if head in followers:          # not the front of a chain
                continue
            chain, cur, seen = [head], head, {head}
            while cur in behind and behind[cur] not in seen:
                cur = behind[cur]
                chain.append(cur)
                seen.add(cur)
            if len(chain) >= BATTLE_TRAIN_MIN:
                rows.append({"Lap": int(lap), "Leader": head, "Cars": chain, "Length": len(chain)})
    return pd.DataFrame(rows, columns=cols)


def _battle_leaderboard(close: pd.DataFrame, battles: pd.DataFrame, trains: pd.DataFrame) -> pd.DataFrame:
    """Per driver: CloseS (time within 1 s), Battles, Passes (in battles), TrainLaps (as follower), TrainLeads."""
    drivers = sorted(set(close["Driver"]) | set(close["Ahead"])) if not close.empty else []
    rows = []
    for d in drivers:
        mine = battles[[d in p for p in battles["Pair"]]] if not battles.empty else battles
        passes = int(((mine["Outcome"] == "Pass") & (mine["Behind"] == d)).sum()) if not mine.empty else 0
        t_laps = int(sum(d in cars[1:] for cars in trains["Cars"])) if not trains.empty else 0
        t_leads = int((trains["Leader"] == d).sum()) if not trains.empty else 0
        rows.append({"Driver": d, "CloseS": float(close.loc[close["Driver"] == d, "CloseS"].sum()),
                     "Battles": len(mine), "Passes": passes, "TrainLaps": t_laps, "TrainLeads": t_leads})
    out = pd.DataFrame(rows, columns=["Driver", "CloseS", "Battles", "Passes", "TrainLaps", "TrainLeads"])
    return out.sort_values("CloseS", ascending=False).reset_index(drop=True)


@st.cache_data(show_spinner=False, ttl=600)
def _fetch_intervals(sess_k: str, _sess_obj) -> list[dict]:
    """Raw OpenF1 intervals for a session (about 4 MB for a race); [] when none or unreachable."""
    return _fetch_openf1_feed("intervals", sess_k, _sess_obj)


@st.cache_data(show_spinner=False, ttl=3600)
def _load_battles(sess_k: str, _sess_obj, laps_df: pd.DataFrame) -> dict:
    """
    Close laps, battles, DRS trains and the leaderboard for a session.

    Returns {"close", "battles", "trains", "leaderboard", "source"}; source is
    "intervals" (OpenF1 feed), "lap ends" (fallback) or "" when nothing usable.
    """
    t0 = _session_t0_utc(_sess_obj)
    rc_df = _session_rc_df(_sess_obj)
    close = _close_laps_from_intervals(_fetch_intervals(sess_k, _sess_obj), laps_df, t0, rc_df)
    source = "intervals"
    if close.empty:
        close, source = _close_laps_from_lap_ends(laps_df, t0, rc_df), "lap ends"
    if close.empty:
        source = ""
    battles = _detect_battles(close, laps_df, t0, rc_df)
    trains = _detect_trains(close)
    return {"close": close, "battles": battles, "trains": trains,
            "leaderboard": _battle_leaderboard(close, battles, trains), "source": source}


# ── Championship Points Progression & Title Scenarios (Issue #214) ────────────
# Jolpica is the authority for standings, wins and results; OpenF1 only supplies the
# before/after points of the loaded session. Progression is summed from paged season
# results (about 8 requests) instead of two standings requests per round, because
# Jolpica answers HTTP 429 after a short burst.
CHAMP_RACE_POINTS = (25, 18, 15, 12, 10, 8, 6, 4, 2, 1)
CHAMP_SPRINT_POINTS = (8, 7, 6, 5, 4, 3, 2, 1)
CHAMP_SPRINT_POINTS_2021 = (3, 2, 1)      # the first sprint season paid the top three only
CHAMP_FL_YEARS = (2019, 2024)             # seasons (inclusive) with +1 for fastest lap in the top 10
CHAMP_NO_POINTS = len(CHAMP_RACE_POINTS) + 1   # stands for any finish outside the points
CHAMP_SETTLED_D = 7                       # days after an event before its points go to the disk cache
CHAMP_PAGE = 100                          # rows per Jolpica page (its maximum)
CHAMP_PACE_S = 0.3                        # pause between paged requests
CHAMP_TABLES = ("drivers", "constructors")


class ChampFetchError(RuntimeError):
    """A Jolpica request failed. Raised inside cached functions so the failure is never cached."""


def _champ_points(year: int, kind: str, position: int) -> int:
    """Points for finishing `position` in a "Race" or "Sprint" of that season (no fastest-lap point)."""
    table = CHAMP_RACE_POINTS
    if kind == "Sprint":
        table = CHAMP_SPRINT_POINTS_2021 if year <= 2021 else CHAMP_SPRINT_POINTS
    return table[position - 1] if 1 <= position <= len(table) else 0


def _champ_fl_point(year: int, kind: str) -> int:
    """1 when this event pays a fastest-lap point (Grands Prix of 2019-2024), else 0."""
    return int(kind == "Race" and CHAMP_FL_YEARS[0] <= year <= CHAMP_FL_YEARS[1])


def _champ_event_max(year: int, kind: str, table: str = "drivers") -> int:
    """Most points one driver (P1) or one constructor (P1 + P2) can take from an event, fastest lap included."""
    best = _champ_points(year, kind, 1) + _champ_fl_point(year, kind)
    return best + (_champ_points(year, kind, 2) if table == "constructors" else 0)


def _champ_max_left(year: int, left: list[dict], table: str = "drivers") -> int:
    """Most points still available to one driver or constructor over the events left."""
    return sum(_champ_event_max(year, e["kind"], table) for e in left)


def _races_in(left: list[dict]) -> int:
    """Grands Prix among the events left; sprint wins do not count when a points tie is broken."""
    return sum(e["kind"] == "Race" for e in left)


def _champ_contention(rows: list[dict], left: list[dict], year: int, table: str = "drivers") -> list[dict]:
    """
    Standings rows plus Gap, Max (points if they take everything left) and Status:
    "champion", "leader", "alive", "countback" or "out".

    Someone is out when another entry already has more points than their Max, or the
    same points and more wins than they can still reach. "countback" means their only
    way through is a points tie decided on wins, or on lower finishes if wins are level.
    """
    if not rows:
        return []
    most, races, out = _champ_max_left(year, left, table), _races_in(left), []
    for i, d in enumerate(rows):
        top, status = d["points"] + most, "alive"
        for j, e in enumerate(rows):
            if i == j or top > e["points"]:
                continue
            if top == e["points"] and d["wins"] + races >= e["wins"]:
                status = "countback"
            else:
                status = "out"
                break
        out.append({**d, "gap": rows[0]["points"] - d["points"], "max": top, "status": status})
    if out[0]["status"] != "out":
        out[0]["status"] = "leader" if any(r["status"] != "out" for r in out[1:]) else "champion"
    return out


def _champ_safe(lead_pts: float, lead_wins: int, rival_pts: float, rival_wins: int) -> bool:
    """True when the leader's total beats the rival's best total, or ties it with strictly more wins."""
    return lead_pts > rival_pts or (lead_pts == rival_pts and lead_wins > rival_wins)


def _leader_requirement(table: list[dict], left: list[dict], year: int) -> dict | None:
    """
    What the leading driver must do to be champion whatever the rivals do.

    {"finish": p}: finishing p-th or better in every event left is enough.
    {"race_wins": n, "sprint_wins": m}: that many wins, and P2 in the rest.
    {"impossible": True}: even winning everything left is not enough on its own.
    The worst case is a rival taking the best place the leader leaves free each time,
    with the fastest-lap point. None when the title is decided or nothing is left.
    """
    if not table or table[0]["status"] != "leader" or not left:
        return None
    lead, rivals = table[0], [r for r in table[1:] if r["status"] != "out"]
    races, sprints = _races_in(left), len(left) - _races_in(left)

    def _secures(finish, race_wins, sprint_wins):
        """Leader wins the given events and takes `finish` in the others; is every rival beaten?"""
        mine, theirs = lead["points"], 0
        for kind, total, won in (("Race", races, race_wins), ("Sprint", sprints, sprint_wins)):
            fl = _champ_fl_point(year, kind)
            mine += won * _champ_points(year, kind, 1) + (total - won) * _champ_points(year, kind, finish)
            theirs += (won * (_champ_points(year, kind, 2) + fl)
                       + (total - won) * (_champ_points(year, kind, 1) + fl))
        return all(_champ_safe(mine, lead["wins"] + race_wins, r["points"] + theirs, r["wins"] + races - race_wins)
                   for r in rivals)

    for finish in range(len(CHAMP_RACE_POINTS), 1, -1):
        if _secures(finish, 0, 0):
            return {"finish": finish}
    for race_wins in range(races + 1):
        for sprint_wins in range(sprints + 1):
            if _secures(2, race_wins, sprint_wins):
                if race_wins == races and sprint_wins == sprints:
                    return {"finish": 1}
                return {"race_wins": race_wins, "sprint_wins": sprint_wins}
    return {"impossible": True}


def _next_event_scenarios(table: list[dict], left: list[dict], year: int) -> list[dict]:
    """
    Ways the leading driver can be champion straight after the next event.

    One row per leader finish that can do it: {"finish": p, "rivals": {id: q}}, where
    q is the best finish each rival may have (1 = any finish, CHAMP_NO_POINTS = must
    score nothing). A rival in the points is assumed to take the fastest-lap point.
    """
    if not table or table[0]["status"] != "leader" or not left:
        return []
    lead, rivals = table[0], [r for r in table[1:] if r["status"] != "out"]
    kind, rest = left[0]["kind"], left[1:]
    is_race, fl = kind == "Race", _champ_fl_point(year, kind)
    rest_max, rest_races = _champ_max_left(year, rest), _races_in(rest)
    out = []
    for a in range(1, CHAMP_NO_POINTS + 1):
        if a > 1 and a < CHAMP_NO_POINTS and not _champ_points(year, kind, a):
            continue   # sprint places outside the points are all the CHAMP_NO_POINTS row
        mine, my_wins = lead["points"] + _champ_points(year, kind, a), lead["wins"] + (is_race and a == 1)
        limits = {}
        for r in rivals:
            for b in range(1, CHAMP_NO_POINTS + 1):
                pts = _champ_points(year, kind, b)
                if b < CHAMP_NO_POINTS and (b == a or not pts):
                    continue
                best = r["points"] + pts + (fl if pts else 0) + rest_max
                if _champ_safe(mine, my_wins, best, r["wins"] + (is_race and b == 1) + rest_races):
                    # With the leader on P1 the rival cannot do better than P2, so P2 means "any"
                    limits[r["id"]] = 1 if b == 1 or (a == 1 and b == 2) else b
                    break
        if len(limits) == len(rivals):
            out.append({"finish": a, "rivals": limits})
    return out


def _earliest_clinch(table: list[dict], left: list[dict], year: int, kind: str = "drivers") -> dict | None:
    """First event after which the leader could be champion: they take the maximum, the rivals score nothing."""
    if not table or table[0]["status"] != "leader":
        return None
    lead, rivals = table[0], [r for r in table[1:] if r["status"] != "out"]
    for k in range(1, len(left) + 1):
        done, rest = left[:k], left[k:]
        mine = lead["points"] + _champ_max_left(year, done, kind)
        if all(_champ_safe(mine, lead["wins"] + _races_in(done), r["points"] + _champ_max_left(year, rest, kind),
                           r["wins"] + _races_in(rest)) for r in rivals):
            return left[k - 1]
    return None


def _magic_number(table: list[dict], left: list[dict], year: int, kind: str = "drivers") -> dict | None:
    """
    {"points", "rival"}: the title is safe once the points the leader scores plus the
    points the closest rival drops from their maximum reach this number.
    """
    rivals = [r for r in table[1:] if r["status"] != "out"] if table else []
    if not rivals or table[0]["status"] != "leader":
        return None
    rival = max(rivals, key=lambda r: r["max"])
    need = rival["max"] - table[0]["points"]
    # Level on points is already enough if the rival cannot reach the leader's wins
    tie_ok = table[0]["wins"] > rival["wins"] + _races_in(left)
    return {"points": need if tie_ok and need > 0 else need + 1, "rival": rival}


def _events_left(sched: pd.DataFrame, round_no: int, done: tuple = ()) -> list[dict]:
    """
    Scoring events from `round_no` on, in order, without the kinds of that round in
    `done`: [{"round", "event", "kind"}]. A weekend's sprint comes before its race.
    """
    out = []
    for _, ev in sched.sort_values("RoundNumber").iterrows():
        rnd = int(ev["RoundNumber"])
        if rnd < round_no or rnd < 1:
            continue
        for kind in (("Sprint", "Race") if _is_sprint_weekend(ev) else ("Race",)):
            if rnd > round_no or kind not in done:
                out.append({"round": rnd, "event": str(ev["EventName"]), "kind": kind})
    return out


def _is_sprint_weekend(ev) -> bool:
    """True when a schedule row has a points-paying sprint."""
    names = [str(ev.get(f"Session{i}", "")) for i in range(1, 6)]
    return "Sprint" in names or "sprint" in str(ev.get("EventFormat", "")).lower()


def _sprint_already_run(ev, session_name: str) -> bool:
    """True when the weekend's sprint comes before `session_name` on the schedule (the order changed in 2024)."""
    names = [str(ev.get(f"Session{i}", "")) for i in range(1, 6)]
    if "Sprint" not in names:
        return False
    canon = _SESSION_CODE_TO_CANONICAL.get(session_name, session_name)
    return canon in names and names.index("Sprint") < names.index(canon)


def _champ_settled(ev) -> bool:
    """True once an event is CHAMP_SETTLED_D days old, so its points can be kept on disk."""
    date = _utc_naive(ev.get("EventDate"))
    return bool(pd.notna(date) and pd.Timestamp.now(tz="UTC").tz_localize(None) - date > pd.Timedelta(days=CHAMP_SETTLED_D))


def _champ_json(path: str, settled: bool) -> dict:
    """`MRData` of a Jolpica path; raises ChampFetchError when the request fails."""
    data = _free_api_get_json(f"{_JOLPICA_BASE}/{path}", use_cache=settled)
    if not isinstance(data, dict) or "MRData" not in data:
        raise ChampFetchError(path)
    return data["MRData"]


@st.cache_data(show_spinner=False, ttl=600)
def _fetch_champ_table(year: int, round_no: int, table: str, settled: bool) -> list[dict]:
    """
    Official "drivers" or "constructors" standings after a round as plain rows
    (id, label = driver code / team name, name, team, points, wins); [] while unpublished.
    """
    ep, key = ("driverStandings", "DriverStandings") if table == "drivers" else ("constructorStandings", "ConstructorStandings")
    lists = _champ_json(f"{year}/{round_no}/{ep}.json?limit={CHAMP_PAGE}", settled).get("StandingsTable", {}).get("StandingsLists", [])
    return [_standings_row(item, table) for item in (lists[0].get(key, []) if lists else [])]


def _fetch_champ_standings(year: int, round_no: int, settled: bool) -> dict:
    """Both tables after a round: {"drivers": [...], "constructors": [...]}."""
    return {t: _fetch_champ_table(year, round_no, t, settled) for t in CHAMP_TABLES}


def _standings_row(item: dict, table: str) -> dict:
    """One Jolpica standings or result item as a row (the identity fields come from _champ_identity)."""
    return {**_champ_identity(item, table), "points": float(item.get("points", 0)), "wins": int(item.get("wins", 0))}


def _champ_identity(item: dict, table: str) -> dict:
    """id / label / name / team of the driver or constructor in a Jolpica item."""
    if table == "constructors":
        c = item.get("Constructor", {})
        return {"id": c.get("constructorId", ""), "label": c.get("name", ""), "name": c.get("name", ""), "team": c.get("name", "")}
    d, teams = item.get("Driver", {}), item.get("Constructors") or [item.get("Constructor", {})]
    family = d.get("familyName", "")
    return {"id": d.get("driverId", ""), "label": d.get("code") or family[:3].upper(),
            "name": f"{d.get('givenName', '')} {family}".strip(), "team": (teams[-1] or {}).get("name", "")}


@st.cache_data(show_spinner=False, ttl=600)
def _fetch_champ_results(year: int, round_no: int, kind: str, settled: bool) -> list[dict]:
    """Jolpica result items of one race or sprint; [] when it has not been published."""
    ep, key = ("sprint", "SprintResults") if kind == "Sprint" else ("results", "Results")
    races = _champ_json(f"{year}/{round_no}/{ep}.json?limit=100", settled).get("RaceTable", {}).get("Races", [])
    return races[0].get(key, []) if races else []


def _add_results(tables: dict, results: list[dict]) -> dict:
    """Standings tables with a sprint's points added and re-sorted (points, then wins, then previous order)."""
    out = {}
    for table in CHAMP_TABLES:
        rows = {r["id"]: dict(r) for r in tables[table]}
        for item in results:
            who = _champ_identity(item, table)
            row = rows.setdefault(who["id"], {**who, "points": 0.0, "wins": 0})
            row["points"] += float(item.get("points", 0))
        out[table] = sorted(rows.values(), key=lambda r: (-r["points"], -r["wins"]))   # stable: keeps the old order on ties
    return out


def _load_championship_state(year: int, round_no: int, session_name: str, before: bool = False) -> dict | None:
    """
    Championship as it stood once the loaded session was over, or with `before=True`
    as it stood going into it.

    Returns {"drivers", "constructors", "left", "label", "pending", "full_round", "done"}:
    `left` lists the scoring events still to come, `pending` is True when the session's
    own points are not published yet (that event then still counts as to come),
    `full_round` is the last round whose race is included and `done` the kinds of the
    loaded round that are. None for testing or an unknown round; raises ChampFetchError
    when Jolpica cannot be reached.
    """
    sched = load_schedule(year)
    match = sched[sched["RoundNumber"] == round_no] if sched is not None and not sched.empty and round_no else None
    if match is None or match.empty:
        return None
    ev = match.iloc[0]
    kind = _SESSION_CODE_TO_CANONICAL.get(session_name, session_name)
    name, sprint_weekend, pending = str(ev["EventName"]), _is_sprint_weekend(ev), False

    if kind == "Race" and not before:
        tables = _fetch_champ_standings(year, round_no, _champ_settled(ev))
        # Straight after a sprint the round's standings may hold the sprint only, so
        # for a recent sprint weekend the race result itself must be published too
        published = bool(tables["drivers"]) and (
            not sprint_weekend or _champ_settled(ev) or bool(_fetch_champ_results(year, round_no, "Race", False)))
        if published:
            return {**tables, "left": _events_left(sched, round_no + 1), "label": f"after the {name} (round {round_no})",
                    "pending": False, "full_round": round_no, "done": ("Sprint", "Race")}
        pending = True

    # Anything else starts from the previous round and adds this weekend's sprint if it has been run
    if round_no > 1:
        prev = sched[sched["RoundNumber"] == round_no - 1]
        tables = _fetch_champ_standings(year, round_no - 1, bool(len(prev)) and _champ_settled(prev.iloc[0]))
        if not tables["drivers"]:
            return None
    else:
        tables = {t: [] for t in CHAMP_TABLES}
    done = ()
    if sprint_weekend and ((kind == "Sprint" and not before) or kind == "Race" or _sprint_already_run(ev, kind)):
        results = _fetch_champ_results(year, round_no, "Sprint", _champ_settled(ev))
        if results:
            tables, done = _add_results(tables, results), ("Sprint",)
        elif kind == "Sprint":
            pending = True
    label = f"after the {name} sprint (round {round_no})" if done else f"going into the {name} (round {round_no})"
    return {**tables, "left": _events_left(sched, round_no, done), "label": label, "pending": pending,
            "full_round": round_no - 1, "done": done}


# ── Championship: this session's swing ──
def _swing_rows(before: list[dict], after: list[dict]) -> list[dict]:
    """Before/after rows from two Jolpica tables, in the order of the table after the session."""
    start = {r["id"]: (i, r) for i, r in enumerate(before, 1)}
    out = []
    for pos, r in enumerate(after, 1):
        was_pos, was = start.get(r["id"], (None, {"points": 0.0}))
        out.append({"label": r["label"], "name": r["name"], "team": r["team"], "start": was["points"], "current": r["points"],
                    "gained": r["points"] - was["points"], "pos_start": was_pos, "pos_current": pos})
    return out


def _openf1_swing(feed: list[dict], names: dict | None) -> list[dict]:
    """
    OpenF1 championship_drivers / championship_teams records as swing rows.
    `names` maps driver number -> (code, name, team); None for the teams feed.
    """
    out = []
    for rec in feed:
        if rec.get("points_current") is None:
            continue
        if names is None:
            team = str(rec.get("team_name") or "")
            label, name = team, team
        else:
            num = str(rec.get("driver_number"))
            if names and num not in names:
                continue   # listed in the championship but not in this session (e.g. a dropped driver)
            label, name, team = names.get(num, (num, num, ""))
        start, pos = float(rec.get("points_start") or 0), rec.get("position_current")
        out.append({"label": label, "name": name, "team": team, "start": start, "current": float(rec["points_current"]),
                    "gained": float(rec["points_current"]) - start, "pos_start": rec.get("position_start"),
                    "pos_current": pos})
    return sorted(out, key=lambda r: (r["pos_current"] is None, r["pos_current"] or 0, -r["current"]))


@st.cache_data(show_spinner=False, ttl=600)
def _load_session_swing(sess_k: str, _sess_obj, year: int, round_no: int, session_name: str) -> dict | None:
    """
    Points and positions before and after the loaded race or sprint:
    {"drivers", "constructors", "source"}. OpenF1 first (2023 on), Jolpica standings
    otherwise; None for sessions that pay no points or when neither has the result.
    """
    if _SESSION_CODE_TO_CANONICAL.get(session_name, session_name) not in ("Race", "Sprint"):
        return None
    if year >= 2023:
        names = {}
        res = getattr(_sess_obj, "results", None)
        if res is not None and not res.empty:
            for _, r in res.iterrows():
                names[str(r.get("DriverNumber"))] = (str(r.get("Abbreviation", "")), str(r.get("FullName", "") or r.get("Abbreviation", "")),
                                                     str(r.get("TeamName", "")))
        drivers = _openf1_swing(_fetch_openf1_feed("championship_drivers", sess_k, _sess_obj), names)
        teams = _openf1_swing(_fetch_openf1_feed("championship_teams", sess_k, _sess_obj), None)
        # All-zero gains mean the feed was not updated after the session
        if drivers and teams and any(r["gained"] for r in drivers):
            return {"drivers": drivers, "constructors": teams, "source": "OpenF1"}
    after = _load_championship_state(year, round_no, session_name)
    if after is None or after["pending"]:
        return None
    before = _load_championship_state(year, round_no, session_name, before=True)
    if before is None:
        return None
    return {t: _swing_rows(before[t], after[t]) for t in CHAMP_TABLES} | {"source": "Jolpica"}


# ── Championship: points by round ──
@st.cache_data(show_spinner=False, ttl=3600)
def _fetch_season_points(year: int, settled: bool) -> pd.DataFrame:
    """Every race and sprint score of a season, one row per driver and event, from paged Jolpica results."""
    rows = []
    for kind, ep, key in (("Race", "results", "Results"), ("Sprint", "sprint", "SprintResults")):
        offset, total = 0, 1
        while offset < total:
            if offset or kind == "Sprint":
                time.sleep(CHAMP_PACE_S)
            data = _champ_json(f"{year}/{ep}.json?limit={CHAMP_PAGE}&offset={offset}", settled)
            total = int(data.get("total", 0))
            for race in data.get("RaceTable", {}).get("Races", []):
                for item in race.get(key, []):
                    d, c = _champ_identity(item, "drivers"), _champ_identity(item, "constructors")
                    rows.append({"Round": int(race["round"]), "Event": race.get("raceName", ""), "Kind": kind,
                                 "drivers": d["id"], "DriverLabel": d["label"], "constructors": c["id"],
                                 "TeamLabel": c["label"], "Points": float(item.get("points", 0))})
            offset += CHAMP_PAGE
    return pd.DataFrame(rows, columns=["Round", "Event", "Kind", "drivers", "DriverLabel", "constructors", "TeamLabel", "Points"])


def _cumulative_points(scores: pd.DataFrame, table: str, full_round: int, partial_kinds: tuple = ()) -> pd.DataFrame:
    """
    Running points total, rounds as rows and driver / constructor ids as columns, up to
    `full_round`, plus the next round's `partial_kinds` (a sprint whose race is still to come).
    """
    keep = scores[(scores["Round"] <= full_round)
                  | ((scores["Round"] == full_round + 1) & scores["Kind"].isin(partial_kinds))]
    if keep.empty:
        return pd.DataFrame()
    return keep.pivot_table(index="Round", columns=table, values="Points", aggfunc="sum", fill_value=0.0).cumsum()


def _apply_adjustments(cum: pd.DataFrame, full_round: int, official) -> tuple[pd.DataFrame, list[dict]]:
    """
    Correct running totals for points added or deducted outside the results, such as
    Racing Point's 15-point penalty in 2020.

    `official(round)` returns {id: points} (or {}). Only the last full round is checked
    first; if it disagrees, the rounds are bisected until each change is pinned to the
    round where it took effect. Returns (totals, [{"id", "round", "points"}]).
    """
    if cum.empty or full_round not in cum.index:
        return cum, []
    seen = {}

    def _offsets(rnd):
        if rnd not in seen:
            off = official(rnd)
            seen[rnd] = {i: round(off[i] - cum.at[rnd, i], 2) for i in cum.columns if i in off} if off else None
        return seen[rnd]

    found = []

    def _walk(lo, at_lo, hi):
        at_hi = _offsets(hi)
        if at_hi is None or at_hi == at_lo:
            return
        if hi - lo <= 1:
            for who, val in at_hi.items():
                step = val - at_lo.get(who, 0.0)
                if step:
                    found.append({"id": who, "round": hi, "points": float(step)})
            return
        mid = (lo + hi) // 2
        at_mid = _offsets(mid)
        if at_mid is None:
            return
        _walk(lo, at_lo, mid)
        _walk(mid, at_mid, hi)

    first = int(cum.index.min())
    _walk(first - 1, {i: 0.0 for i in cum.columns}, full_round)
    out = cum.copy()
    for f in found:
        out.loc[out.index >= f["round"], f["id"]] += f["points"]
    return out, found


@st.cache_data(show_spinner=False, ttl=3600)
def _build_points_progression(year: int, full_round: int, partial_kinds: tuple = ()) -> dict | None:
    """
    Cumulative points by round for both tables, matched to the official standings:
    {"drivers": {"points": DataFrame, "labels": {id: label}, "teams": {id: team}, "adjustments": [...]},
    "constructors": {...}, "events": {round: name}}. None when no round has been scored.
    """
    sched = load_schedule(year)
    dates = {int(e["RoundNumber"]): e for _, e in sched.iterrows()}
    scores = _fetch_season_points(year, _champ_settled(dates[max(dates)]))
    out = {"events": dict(zip(scores["Round"], scores["Event"]))}
    for table, label in (("drivers", "DriverLabel"), ("constructors", "TeamLabel")):
        cum = _cumulative_points(scores, table, full_round, partial_kinds)
        if cum.empty:
            return None

        def _official(rnd, _table=table):
            time.sleep(CHAMP_PACE_S)
            rows = _fetch_champ_table(year, rnd, _table, rnd in dates and _champ_settled(dates[rnd]))
            return {r["id"]: r["points"] for r in rows}

        cum, adjustments = _apply_adjustments(cum, full_round, _official)
        last = scores.drop_duplicates(table, keep="last").set_index(table)
        out[table] = {"points": cum, "labels": last[label].to_dict(), "teams": last["TeamLabel"].to_dict(), "adjustments": adjustments}
    return out


# ── Safety Car / VSC Strategy Impact (Issue #215) ─────────────────────────────
# Who gained and who lost from each neutralisation. Periods come from
# _neutral_periods (race control); overlapping ones (a VSC turned into a Safety Car)
# are merged. For each period:
#   - Laps: "before" = the last lap completed before the call; "restart" = the last
#     neutralised lap (the order at the restart line); "after" = the first racing
#     lap. Positions are each car's order at the end of those laps.
#   - Gain from the pits = before - restart (cars cannot overtake under SC / VSC, so
#     order changes there come from pit stops); gain on track = restart - after.
#   - A stop is "under" the period when pit entry (PitInTime) falls inside it. Its
#     time lost is in-lap + out-lap minus, for each, the median of the laps other
#     cars began within a minute of it without pitting, so a lap behind the Safety
#     Car is compared with other laps behind it.
#     The green-flag pit loss is the median of the same measure over stops with
#     both laps fully green; saved = green loss - this stop's loss.
SCI_KINDS = {"SC": "Safety Car", "VSC": "Virtual Safety Car", "RED": "Red flag"}
SCI_RANK = {"VSC": 0, "SC": 1, "RED": 2}       # a merged period takes the most severe kind
SCI_MIN_REF_CARS = 2                          # clean laps needed for a reference time
SCI_REF_WINDOW_S = 60.0                       # ... started within this many seconds of the lap


def _merge_periods(periods: list[dict]) -> list[dict]:
    """Merge overlapping periods; the merged one keeps the earliest start, latest end and most severe kind."""
    out = []
    for p in sorted(periods, key=lambda p: p["start"]):
        if out and p["start"] <= out[-1]["end"]:
            last = out[-1]
            last["end"] = max(last["end"], p["end"])
            last["kinds"] = last["kinds"] + [p["kind"]] if p["kind"] not in last["kinds"] else last["kinds"]
            if SCI_RANK[p["kind"]] > SCI_RANK[last["kind"]]:
                last["kind"] = p["kind"]
        else:
            out.append({**p, "kinds": [p["kind"]]})
    return out


def _lap_starts(laps_df: pd.DataFrame, t0) -> pd.Series:
    """Lap number -> UTC start of that lap by the first car to begin it (the leader); sorted."""
    if laps_df is None or laps_df.empty or "LapNumber" not in laps_df.columns:
        return pd.Series(dtype="datetime64[ns]")
    start = pd.Series(pd.NaT, index=laps_df.index, dtype="datetime64[ns]")
    if "LapStartDate" in laps_df.columns:
        start = pd.to_datetime(laps_df["LapStartDate"], utc=True, errors="coerce").dt.tz_localize(None).astype("datetime64[ns]")
    t0 = _utc_naive(t0) if t0 is not None else pd.NaT
    if pd.notna(t0) and "LapStartTime" in laps_df.columns:
        start = start.fillna(t0 + pd.to_timedelta(laps_df["LapStartTime"], errors="coerce"))
    d = pd.DataFrame({"lap": pd.to_numeric(laps_df["LapNumber"], errors="coerce"), "start": start}).dropna()
    return d.groupby(d["lap"].astype(int))["start"].min().sort_index()


def _lap_at(starts: pd.Series, t) -> int | None:
    """The lap being run at UTC `t` (the last lap that started at or before it); None before lap 1."""
    began = starts[starts <= t]
    return int(began.index[-1]) if not began.empty else None


def _period_laps(period: dict, starts: pd.Series, last_lap: int) -> dict:
    """Lap numbers of a period: start, restart (first racing lap, None if it never resumed), before, pre and after."""
    start_lap = _lap_at(starts, period["start"]) or 1
    restart = None
    if period["end"] != pd.Timestamp.max:
        # SC restarts are a lap start; a VSC ends mid-lap, so racing resumes on that lap
        restart = _lap_at(starts, period["end"] + pd.Timedelta(seconds=1))
        if restart is not None and restart > last_lap:
            restart = None
    pre = max(restart - 1, start_lap) if restart else last_lap
    after = pre + 1 if restart and pre + 1 <= last_lap else None
    return {"start_lap": start_lap, "restart_lap": restart, "before_lap": max(start_lap - 1, 1), "pre_lap": pre,
            "after_lap": after}


def _lap_table(laps_df: pd.DataFrame, t0) -> pd.DataFrame:
    """Driver, lap, start (UTC), s (lap time) and pit (in- or out-lap) for every lap with a start time."""
    d = laps_df.dropna(subset=["LapNumber"])
    start = pd.Series(pd.NaT, index=d.index, dtype="datetime64[ns]")
    if "LapStartDate" in d.columns:
        start = pd.to_datetime(d["LapStartDate"], utc=True, errors="coerce").dt.tz_localize(None).astype("datetime64[ns]")
    t0 = _utc_naive(t0) if t0 is not None else pd.NaT
    if pd.notna(t0) and "LapStartTime" in d.columns:
        start = start.fillna(t0 + pd.to_timedelta(d["LapStartTime"], errors="coerce"))
    pit = (d["PitInTime"].notna() | d["PitOutTime"].notna()) if {"PitInTime", "PitOutTime"} <= set(d.columns) \
        else pd.Series(False, index=d.index)
    return pd.DataFrame({"Driver": d["Driver"].astype(str).values, "lap": d["LapNumber"].astype(int).values,
                         "start": start.values, "s": pd.to_timedelta(d["LapTime"], errors="coerce").dt.total_seconds().values,
                         "pit": pit.values})


def _ref_lap_time(laps: pd.DataFrame, driver: str, lap: int) -> float | None:
    """
    Median time of the laps other cars started within SCI_REF_WINDOW_S of this one,
    without a pit stop. Matching by time rather than lap number compares a lapped car
    with the cars around it on track, and a lap behind the Safety Car with other
    laps behind it.
    """
    own = laps[(laps["Driver"] == driver) & (laps["lap"] == lap)]
    if own.empty or pd.isna(own["start"].iloc[0]):
        return None
    near = laps[(laps["Driver"] != driver) & ~laps["pit"] & laps["s"].notna()
                & ((laps["start"] - own["start"].iloc[0]).abs() <= pd.Timedelta(seconds=SCI_REF_WINDOW_S))]
    return float(near["s"].median()) if len(near) >= SCI_MIN_REF_CARS else None


def _stop_loss(laps: pd.DataFrame, driver: str, in_lap: int) -> float | None:
    """Seconds a stop cost: in-lap + out-lap minus the reference time of each."""
    total = 0.0
    for n in (in_lap, in_lap + 1):
        own = laps[(laps["Driver"] == driver) & (laps["lap"] == n)]["s"]
        ref = _ref_lap_time(laps, driver, n)
        if own.empty or pd.isna(own.iloc[0]) or ref is None:
            return None
        total += float(own.iloc[0]) - ref
    return round(total, 2)


def _pit_entries(laps_df: pd.DataFrame, t0) -> pd.DataFrame:
    """Every pit entry: Driver, Lap (the in-lap) and utc."""
    if "PitInTime" not in laps_df.columns:
        return pd.DataFrame(columns=["Driver", "Lap", "utc"])
    p = laps_df[laps_df["PitInTime"].notna()].dropna(subset=["LapNumber"])
    return pd.DataFrame({"Driver": p["Driver"].astype(str).values, "Lap": p["LapNumber"].astype(int).values,
                         "utc": _clock_to_utc(p["PitInTime"], t0).values})


def _green_pit_loss(entries: pd.DataFrame, laps: pd.DataFrame, spans: list[tuple]) -> float | None:
    """Median time lost by stops whose in- and out-lap were both green (lap 1 left out)."""
    def _green(drv, n):
        row = laps[(laps["Driver"] == drv) & (laps["lap"].isin((n, n + 1)))].sort_values("lap")
        if len(row) < 2 or row["start"].isna().any():
            return False
        a, b = row["start"].iloc[0], row["start"].iloc[1] + pd.Timedelta(seconds=float(row["s"].iloc[1] or 0) if pd.notna(row["s"].iloc[1]) else 0)
        return not any(s0 <= b and a <= s1 for s0, s1 in spans)
    losses = [_stop_loss(laps, e.Driver, e.Lap) for e in entries.itertuples(index=False)
              if e.Lap >= 2 and _green(e.Driver, e.Lap)]
    losses = [v for v in losses if v is not None]
    return round(float(np.median(losses)), 2) if losses else None


def _build_sc_impact(laps_df: pd.DataFrame, rc_df: pd.DataFrame | None, t0) -> dict:
    """
    {"periods": [...], "green_loss": s or None}. Each period: kind, kinds, label,
    start / end (UTC), the lap numbers of _period_laps, duration_s, stops, saved_s
    (median over its stops) and table, one row per car running before it.
    """
    empty = {"periods": [], "green_loss": None}
    if laps_df is None or laps_df.empty or not {"Driver", "LapNumber", "Position"} <= set(laps_df.columns):
        return empty
    starts = _lap_starts(laps_df, t0)
    periods = _merge_periods(_neutral_periods(rc_df, laps_df, t0))
    if starts.empty or not periods:
        return empty
    last_lap = int(starts.index.max())
    lap_info = [_period_laps(p, starts, last_lap) for p in periods]

    d = laps_df.dropna(subset=["LapNumber", "Position"])
    pos = {(str(r.Driver), int(r.LapNumber)): int(r.Position) for r in d.itertuples(index=False)}
    end_time = ({(str(r.Driver), int(r.LapNumber)): r.Time for r in d.itertuples(index=False)}
                if "Time" in d.columns else {})
    by_pos = {(lap, p): drv for (drv, lap), p in pos.items()}
    lap_s = {(str(r.Driver), int(r.LapNumber)): r for r in d.itertuples(index=False)}
    laps = _lap_table(laps_df, t0)
    entries = _pit_entries(laps_df, t0)
    green = _green_pit_loss(entries, laps, [(p["start"], min(p["end"], pd.Timestamp("2262-01-01"))) for p in periods])

    def _gap(drv, lap):
        """Seconds behind the car one place ahead at the end of `lap`."""
        p = pos.get((drv, lap))
        ahead = by_pos.get((lap, p - 1)) if p else None
        a, b = end_time.get((drv, lap)), end_time.get((ahead, lap))
        if ahead is None or a is None or b is None or pd.isna(a) or pd.isna(b):
            return None
        return round(float(pd.Timedelta(a - b).total_seconds()), 2)

    out = []
    for p, li in zip(periods, lap_info):
        hi = p["end"] if p["end"] != pd.Timestamp.max else pd.Timestamp("2262-01-01")
        under = entries[(entries["utc"] >= p["start"]) & (entries["utc"] <= hi)].sort_values("utc")
        first_stop = under.drop_duplicates("Driver")
        stops = dict(zip(first_stop["Driver"], first_stop["Lap"]))
        rows = []
        for drv in sorted({k[0] for k in pos if k[1] == li["before_lap"]}, key=lambda x: pos[(x, li["before_lap"])]):
            before, at_restart = pos[(drv, li["before_lap"])], pos.get((drv, li["pre_lap"]))
            after = pos.get((drv, li["after_lap"])) if li["after_lap"] else None
            loss = _stop_loss(laps, drv, stops[drv]) if drv in stops and p["kind"] != "RED" else None
            row = lap_s.get((drv, li["after_lap"])) if li["after_lap"] else None
            lt = pd.to_timedelta(getattr(row, "LapTime", None), errors="coerce") if row is not None else pd.NaT
            rows.append({
                "Driver": drv, "Before": before, "Restart": at_restart, "After": after,
                "GainPits": before - at_restart if at_restart else None,
                "GainTrack": at_restart - after if at_restart and after else None,
                "Gain": before - (after or at_restart) if (after or at_restart) else None,
                "Pitted": drv in stops, "PitLap": stops.get(drv), "LossS": loss,
                "SavedS": round(green - loss, 2) if green is not None and loss is not None else None,
                "GapStartS": _gap(drv, li["pre_lap"]) if li["after_lap"] else None,
                "GapEndS": _gap(drv, li["after_lap"]) if li["after_lap"] else None,
                "RestartLapS": round(lt.total_seconds(), 3) if pd.notna(lt) else None,
                "SpeedST": float(getattr(row, "SpeedST")) if row is not None and pd.notna(getattr(row, "SpeedST", np.nan)) else None,
                "Status": "Retired" if at_restart is None or (li["after_lap"] and after is None) else "Running",
            })
        table = pd.DataFrame(rows)
        saved = table["SavedS"].dropna() if not table.empty else pd.Series(dtype=float)
        lab = " → ".join(SCI_KINDS[k] for k in p["kinds"])
        laps_txt = f"lap {li['start_lap']}" + (f"–{li['pre_lap']}" if li["pre_lap"] > li["start_lap"] else "")
        out.append({**p, **li, "label": f"{lab}, {laps_txt}",
                    "duration_s": round((p["end"] - p["start"]).total_seconds(), 1) if p["end"] != pd.Timestamp.max else None,
                    "stops": len(stops), "saved_s": round(float(saved.median()), 2) if not saved.empty else None,
                    "table": table})
    return {"periods": out, "green_loss": green}


@st.cache_data(show_spinner=False, ttl=3600)
def _load_sc_impact(sess_k: str, _sess_obj, laps_df: pd.DataFrame) -> dict:
    """_build_sc_impact for a loaded session, from its race control messages and session start."""
    try:
        return _build_sc_impact(laps_df, _session_rc_df(_sess_obj), _session_t0_utc(_sess_obj))
    except Exception as exc:
        logging.debug(f"SC impact failed for {sess_k}: {exc}")
        return {"periods": [], "green_loss": None}


# ── Race Replay data (Issue #224) ─────────────────────────────────────────────
REPLAY_FILES_URL = "https://parekhrohan21.github.io/fastf1_pitwall/data/"


@st.cache_data(show_spinner=False, ttl=3600, max_entries=4)
def _load_replay(sess_k: str, _sess_obj, race: bool) -> bytes | None:
    """
    The session as replay bytes for web/replay.js (see src/data/replay.py), or None without real positions.

    Free-API sessions have no positions of their own, so their races use the file the GitHub Pages
    app publishes (OpenF1 data, 2023 on).
    """
    try:
        if isinstance(_sess_obj, FreeF1Session):
            key = _resolve_radio_session_key(_sess_obj) if race else None
            if key is None:
                return None
            r = curl_requests.get(f"{REPLAY_FILES_URL}{int(key)}.bin", timeout=20)
            return r.content if r.status_code == 200 and r.content[:2] == b"\x1f\x8b" else None     # gzip
        t0, rc = _session_t0_utc(_sess_obj), _session_rc_df(_sess_obj)
        messages = []
        if rc is not None and not rc.empty and pd.notna(t0):
            secs = (_clock_to_utc(rc["Time"], t0) - _utc_naive(t0)).dt.total_seconds()
            flags = rc["Flag"].fillna("").astype(str) if "Flag" in rc.columns else [""] * len(rc)
            messages = [(float(s), str(m), str(f)) for s, m, f in zip(secs, rc["Message"], flags) if pd.notna(s)]
        return replay.encode(*replay.from_session(_sess_obj, _sess_obj.laps, messages, _team_colour, race))
    except Exception as exc:
        logging.warning(f"Race replay unavailable for {sess_k}: {exc!r}")
        return None


@st.cache_data(show_spinner=False, ttl=3600, max_entries=16)
def _replay_corners(sess_k: str, _sess_obj) -> list[list]:
    """Official corners for the replay's corner camera as [number, letter, x, y]; [] when not known."""
    try:
        if isinstance(_sess_obj, FreeF1Session):        # its get_circuit_info can fall back to estimated corners
            found = [(c["number"], c.get("letter"), c["trackPosition"]["x"], c["trackPosition"]["y"])
                     for c in (_sess_obj._fetch_raw_multiviewer_circuit() or {}).get("corners") or []]
        else:
            found = _sess_obj.get_circuit_info().corners[["Number", "Letter", "X", "Y"]].itertuples(index=False)
        return [[int(n), str(letter or ""), round(float(x)), round(float(y))] for n, letter, x, y in found]
    except Exception as exc:
        logging.warning(f"Replay corners unavailable for {sess_k}: {exc!r}")
        return []


# ── Ghost Lap Head-to-Head Animation (Issue #216) ─────────────────────────────
# CHANGE (#216): Align two selected laps onto a shared time base so both cars
# can race head-to-head on the circuit outline with live gap, speed and gear.
# Reuses _monotone_trace() and _sector_distances() from Micro-Sector (#199) so
# the final gap at the finish line matches the official lap time difference.
GHOST_LAP_STEP_S = 0.5       # target frame interval (s); ~160-200 frames for a normal lap
GHOST_LAP_MAX_FRAMES = 300   # cap frame count on long/wet laps to keep browser payloads light
GHOST_TRACK_MAX_PTS = 400    # thinned static circuit outline points (drawn once, not per frame)


def _build_ghost_lap_data(
    tel1_df: pd.DataFrame,
    tel2_df: pd.DataFrame,
    lap_times_s: tuple | None = None,
    sector_times_s: tuple | None = None,
    step_s: float = GHOST_LAP_STEP_S,
    max_frames: int = GHOST_LAP_MAX_FRAMES,
) -> dict | None:
    """Build time-aligned Ghost Lap animation arrays for two laps on the same circuit (#216).

    Reuses `_monotone_trace` and `_sector_distances` from `#199` so both traces have
    monotonic distance and endpoints anchored to official lap times when available.
    Positive `gap_s` means Driver 1 is ahead (Driver 2 reaches that point later); at the
    finish line `final_gap_s == dur2 - dur1`.
    """
    # 1. Clean both telemetry traces and anchor ends to official lap times when supplied
    lt1, lt2 = tuple(lap_times_s)[:2] if lap_times_s and len(lap_times_s) >= 2 else (None, None)
    tr1, tr2 = _monotone_trace(tel1_df, lt1), _monotone_trace(tel2_df, lt2)
    if tr1 is None or tr2 is None:
        return None
    if not {"X", "Y"} <= set(tr1.columns) or not {"X", "Y"} <= set(tr2.columns):
        return None

    x1_raw = pd.to_numeric(tr1["X"], errors="coerce").astype(float).to_numpy()
    y1_raw = pd.to_numeric(tr1["Y"], errors="coerce").astype(float).to_numpy()
    x2_raw = pd.to_numeric(tr2["X"], errors="coerce").astype(float).to_numpy()
    y2_raw = pd.to_numeric(tr2["Y"], errors="coerce").astype(float).to_numpy()
    ok1 = np.isfinite(x1_raw) & np.isfinite(y1_raw)
    ok2 = np.isfinite(x2_raw) & np.isfinite(y2_raw)
    if ok1.sum() < 10 or ok2.sum() < 10:
        return None

    # 2. Align Driver 2's distance onto Driver 1's reference lap length L using sector knots
    L = float(tr1["Distance"].iloc[-1])
    L2 = float(tr2["Distance"].iloc[-1])
    d1 = tr1["Distance"].to_numpy(dtype=float)
    d2_raw = tr2["Distance"].to_numpy(dtype=float)
    st_ = tuple(sector_times_s) if sector_times_s else ()
    s1_s, s2_s = (st_[0], st_[1]) if len(st_) >= 2 else (None, None)
    sec_bounds = _sector_distances(tr1, s1_s, s2_s, L)
    knots2, knots1 = [0.0, L2], [0.0, L]
    if len(st_) >= 4 and st_[2] and st_[3]:
        b2 = _sector_distances(tr2, st_[2], st_[3], L2)
        if b2 != [L2 / 3.0, 2.0 * L2 / 3.0] and sec_bounds != [L / 3.0, 2.0 * L / 3.0]:
            knots2, knots1 = [0.0, *b2, L2], [0.0, *sec_bounds, L]
    d2 = np.interp(d2_raw, knots2, knots1)

    # 3. Normalise elapsed time arrays so each trace spans [0, dur_i] exactly
    t1 = tr1["_t"].to_numpy(dtype=float).copy()
    t2 = tr2["_t"].to_numpy(dtype=float).copy()
    if t1[-1] <= 0 or t2[-1] <= 0:
        return None
    dur1 = float(lt1) if lt1 and np.isfinite(lt1) and lt1 > 0 else float(t1[-1])
    dur2 = float(lt2) if lt2 and np.isfinite(lt2) and lt2 > 0 else float(t2[-1])
    if abs(t1[-1] - dur1) > 1e-6:
        t1 = t1 * (dur1 / t1[-1])
    if abs(t2[-1] - dur2) > 1e-6:
        t2 = t2 * (dur2 / t2[-1])

    # 4. Build the shared animation clock from 0 to max(dur1, dur2), capped at max_frames
    t_end = max(dur1, dur2)
    eff_step = max(float(step_s), t_end / max(int(max_frames) - 1, 1))
    t_grid = np.arange(0.0, t_end, eff_step, dtype=float)
    if len(t_grid) == 0 or t_end - t_grid[-1] > 1e-6:
        t_grid = np.append(t_grid, t_end)
    else:
        t_grid[-1] = t_end

    def _interp_ch(tr, t_arr, t_q, col, default=np.nan):
        if col not in tr.columns:
            return np.full(len(t_q), default, dtype=float)
        v = pd.to_numeric(tr[col], errors="coerce").astype(float).to_numpy()
        ok = np.isfinite(v)
        if ok.sum() < 2:
            return np.full(len(t_q), default, dtype=float)
        return np.interp(t_q, t_arr[ok], v[ok])

    def _step_ch(tr, t_arr, t_q, col):
        # Discrete channel (nGear): nearest-previous sample avoids fractional gears
        if col not in tr.columns:
            return np.full(len(t_q), np.nan, dtype=float)
        v = pd.to_numeric(tr[col], errors="coerce").astype(float).to_numpy()
        idx = np.clip(np.searchsorted(t_arr, t_q, side="right") - 1, 0, len(t_arr) - 1)
        return v[idx]

    # 5. Clamp each car's clock at its own finish time so the faster car rests at the line
    tq1 = np.minimum(t_grid, dur1)
    tq2 = np.minimum(t_grid, dur2)
    dist1 = np.interp(tq1, t1, d1)
    dist2 = np.interp(tq2, t2, d2)

    car1 = {
        "x": np.interp(tq1, t1[ok1], x1_raw[ok1]),
        "y": np.interp(tq1, t1[ok1], y1_raw[ok1]),
        "dist": dist1,
        "speed": _interp_ch(tr1, t1, tq1, "Speed"),
        "gear": _step_ch(tr1, t1, tq1, "nGear"),
    }
    car2 = {
        "x": np.interp(tq2, t2[ok2], x2_raw[ok2]),
        "y": np.interp(tq2, t2[ok2], y2_raw[ok2]),
        "dist": dist2,
        "speed": _interp_ch(tr2, t2, tq2, "Speed"),
        "gear": _step_ch(tr2, t2, tq2, "nGear"),
    }

    # 6. Running gap (s): when Driver 2 reaches Driver 1's current track distance minus tq1.
    #    Positive = Driver 1 ahead; at the finish (dist1 == L) this equals dur2 - dur1 exactly.
    t2_at_d1 = np.interp(dist1, d2, t2)
    gap_s = t2_at_d1 - tq1

    # 7. Thin static circuit outline from Driver 1's valid X/Y coordinates (drawn once)
    tx, ty = x1_raw[ok1], y1_raw[ok1]
    thin = max(1, len(tx) // GHOST_TRACK_MAX_PTS)
    track_x, track_y = tx[::thin], ty[::thin]
    if len(track_x) >= 2 and (track_x[-1] != tx[-1] or track_y[-1] != ty[-1]):
        track_x = np.append(track_x, tx[-1])
        track_y = np.append(track_y, ty[-1])

    synthetic = any(
        "Source" in df.columns and (df["Source"].astype(str) == "Synthetic").any()
        for df in (tel1_df, tel2_df) if df is not None
    )
    return {
        "t_grid": t_grid,
        "dur1": dur1,
        "dur2": dur2,
        "final_gap_s": float(dur2 - dur1),
        "track_x": track_x,
        "track_y": track_y,
        "car1": car1,
        "car2": car2,
        "gap_s": gap_s,
        "synthetic": synthetic,
    }


@st.cache_data(show_spinner=False, ttl=3600)
def _build_ghost_lap_cached(
    cache_key: str,
    tel1_df: pd.DataFrame,
    tel2_df: pd.DataFrame,
    lap_times_s: tuple | None = None,
    sector_times_s: tuple | None = None,
) -> dict | None:
    """Cached wrapper around `_build_ghost_lap_data` keyed on `cache_key` (#216)."""
    return _build_ghost_lap_data(tel1_df, tel2_df, lap_times_s=lap_times_s, sector_times_s=sector_times_s)

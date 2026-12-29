"""
Compact race replay files, shared by the GitHub Pages app and the dashboard (issue #224).

A replay is one gzip file: a 4-byte little-endian header length, a JSON header, then the car
positions as Int16 (little-endian), driver by driver: all x values, then all y values. Each
series is stored as differences from the previous sample, which compresses far better.
`web/replay.js` (`decodeReplay`) is the reader; change `VERSION` whenever the layout changes.

Only numpy and pandas are used, so the GitHub Action that builds the files stays small.
"""
from __future__ import annotations

import gzip
import json
import struct

import numpy as np
import pandas as pd

VERSION = 1
STEP_S = 0.5            # one position every half second; the player draws a curve between them
LEAD_S = 15.0           # seconds shown before lights out
TAIL_S = 20.0           # and after the last car finishes
MAX_GAP_S = 5.0         # longer holes in the feed are left empty, not drawn as a straight line
GAP_STEP_S = 4.0        # OpenF1 publishes gaps about every 4 s
STOPPED_UNITS = 50      # 5 m (positions are in 1/10 m)
EMPTY = -32768          # Int16 marker for "no position"
FLAG_KINDS = ("SC", "VSC", "RED")


# ── File format ──────────────────────────────────────────────────────────────

def encode(header: dict, grid: np.ndarray) -> bytes:
    """Pack `header` and an Int16 `grid` of shape (drivers, 2, samples) into replay bytes."""
    grid = np.asarray(grid, dtype=np.int16)
    head = json.dumps({**header, "v": VERSION, "n": int(grid.shape[2]), "dt": STEP_S},
                      separators=(",", ":"), ensure_ascii=False).encode()
    # uint16 arithmetic wraps around, and the reader wraps back, so any jump survives
    flat = grid.astype(np.uint16)
    delta = np.concatenate([flat[..., :1], flat[..., 1:] - flat[..., :-1]], axis=2)
    return gzip.compress(struct.pack("<I", len(head)) + head + delta.astype("<u2").tobytes(), 9, mtime=0)


def decode(blob: bytes) -> tuple[dict, np.ndarray]:
    """Inverse of `encode`, for tests and tools."""
    raw = gzip.decompress(blob)
    size = struct.unpack("<I", raw[:4])[0]
    head = json.loads(raw[4:4 + size])
    delta = np.frombuffer(raw[4 + size:], dtype="<u2").reshape(len(head["drivers"]), 2, head["n"])
    return head, np.cumsum(delta, axis=2, dtype=np.uint16).astype(np.int16)


# ── Building blocks ──────────────────────────────────────────────────────────

def resample(t: np.ndarray, x: np.ndarray, y: np.ndarray, grid_t: np.ndarray) -> np.ndarray:
    """Positions of one car on `grid_t` as Int16 (2, n); `EMPTY` where the feed has no data."""
    out = np.full((2, len(grid_t)), EMPTY, dtype=np.int16)
    t, x, y = (np.asarray(a, dtype=float) for a in (t, x, y))
    ok = np.isfinite(t) & np.isfinite(x) & np.isfinite(y) & ~((x == 0) & (y == 0))   # 0,0 = no signal
    t, x, y = t[ok], x[ok], y[ok]
    if len(t) < 2:
        return out
    t, first = np.unique(t, return_index=True)
    x, y = x[first], y[first]
    nxt = np.clip(np.searchsorted(t, grid_t), 1, len(t) - 1)
    known = (grid_t >= t[0]) & (grid_t <= t[-1]) & (t[nxt] - t[nxt - 1] <= MAX_GAP_S)
    for row, v in enumerate((x, y)):
        out[row, known] = np.clip(np.round(np.interp(grid_t[known], t, v)), -32767, 32767)
    return out


def stopped_at(track: np.ndarray, start_s: float) -> float | None:
    """Time a car stopped for good, or None when it was still moving in the last minute."""
    seen = np.flatnonzero(track[0] != EMPTY)
    if not len(seen):
        return round(start_s, 1)
    xy = track[:, seen].astype(float)
    away = np.hypot(xy[0] - xy[0, -1], xy[1] - xy[1, -1]) > STOPPED_UNITS
    last = seen[np.flatnonzero(away)[-1]] if away.any() else 0
    if (track.shape[1] - 1 - last) * STEP_S <= 60 + TAIL_S:
        return None
    return round(start_s + float(last) * STEP_S, 1)


def flag_periods(messages: list[tuple[float, str, str]], end_s: float) -> list[list]:
    """
    Safety Car, VSC and red flag periods as [start, end, kind] from (time, message, flag).

    For drawing only: a period ends with the message that ends it. The strategy section uses
    `_neutral_periods` in loader.py, which follows the leader to the actual restart.
    """
    out, open_ = [], None
    for t, msg, flag in sorted(messages, key=lambda m: m[0]):
        msg = msg.upper()
        vsc = msg.startswith("VSC") or "VIRTUAL SAFETY CAR" in msg
        if flag.upper() == "RED" or msg.startswith("RED FLAG"):
            kind = "RED"
        elif vsc and "ENDING" not in msg and "DEPLOYED" in msg:
            kind = "VSC"
        elif not vsc and "SAFETY CAR DEPLOYED" in msg:
            kind = "SC"
        elif (vsc and "ENDING" in msg) or "SAFETY CAR IN THIS LAP" in msg:
            kind = None
        elif open_ and open_[1] == "RED" and ("RESUME" in msg or "PIT EXIT OPEN" in msg):
            kind = None
        else:
            continue
        if open_ and open_[1] == kind:
            continue
        if open_ and t > open_[0]:
            out.append([round(open_[0], 1), round(t, 1), open_[1]])
        open_ = (t, kind) if kind else None
    if open_:
        out.append([round(open_[0], 1), round(end_s, 1), open_[1]])
    return out


def order_events(rows: list[tuple[float, int, int]], start_s: float) -> list[list]:
    """[time, driver index, position] changes; everything before `start_s` becomes the grid order."""
    grid, later = {}, []
    for t, drv, pos in sorted(rows):
        if t <= start_s:
            grid[drv] = pos
        else:
            later.append([round(t, 1), drv, pos])
    return [[round(start_s, 1), d, p] for d, p in sorted(grid.items(), key=lambda i: i[1])] + later


# ── From OpenF1 (GitHub Pages files) ─────────────────────────────────────────

def _seconds(values, t0: pd.Timestamp) -> np.ndarray:
    return ((pd.to_datetime(pd.Series(values), utc=True, format="ISO8601") - t0).dt.total_seconds()).to_numpy()


def from_openf1(session: dict, fetch, meeting_name: str) -> tuple[dict, np.ndarray]:
    """
    Build a replay from OpenF1. `fetch(endpoint, query)` returns the rows of one request.

    Raises ValueError when the session has no usable laps or positions.
    """
    key = f"session_key={session['session_key']}"
    laps = pd.DataFrame(fetch("laps", key))
    drivers = fetch("drivers", key)
    if laps.empty or not drivers or "date_start" not in laps:
        raise ValueError("no laps")
    laps["start"] = pd.to_datetime(laps["date_start"], utc=True, format="ISO8601")
    first = laps[laps["lap_number"] == 1]["start"].dropna()
    t0 = first.min() if len(first) else laps["start"].dropna().min()
    if pd.isna(t0):
        raise ValueError("no lap start times")
    laps["t"] = (laps["start"] - t0).dt.total_seconds()
    ends = laps["t"] + pd.to_numeric(laps["lap_duration"], errors="coerce")
    end_s = float(np.nanmax([ends.max(), laps["t"].max()])) + TAIL_S

    seen = {}
    for d in drivers:       # OpenF1 can repeat a driver
        seen.setdefault(int(d["driver_number"]), d)
    nums = sorted(n for n in seen if (laps["driver_number"] == n).any())
    index = {n: i for i, n in enumerate(nums)}

    # Positions come in 5-minute pieces: a whole race in one answer is over 80 MB
    stamp = "%Y-%m-%dT%H:%M:%S"
    at = t0 - pd.Timedelta(seconds=LEAD_S + 5)
    stop = t0 + pd.Timedelta(seconds=end_s + 5)
    parts = []
    while at < stop:
        nxt = min(at + pd.Timedelta(minutes=5), stop)
        rows = fetch("location", f"{key}&date>={at.strftime(stamp)}&date<{nxt.strftime(stamp)}")
        if rows:
            parts.append(pd.DataFrame(rows)[["date", "driver_number", "x", "y"]])
        at = nxt
    if not parts:
        raise ValueError("no positions")
    loc = pd.concat(parts, ignore_index=True)
    loc["t"] = _seconds(loc["date"], t0)
    grid_t = np.arange(-LEAD_S, end_s, STEP_S)
    by_driver = {n: g for n, g in loc.groupby("driver_number")}
    grid = np.stack([resample(*(by_driver[n][c].to_numpy() for c in "txy"), grid_t) if n in by_driver
                     else np.full((2, len(grid_t)), EMPTY, dtype=np.int16) for n in nums])

    clean = laps[laps["t"].notna() & (laps["lap_number"] > 1) & ~laps["is_pit_out_lap"].fillna(False).astype(bool)]
    track = _outline(clean.assign(dur=pd.to_numeric(clean["lap_duration"], errors="coerce")).dropna(subset=["dur"]), by_driver)

    rc = fetch("race_control", key)
    messages = [(float(t), str(r.get("message") or ""), str(r.get("flag") or ""))
                for r, t in zip(rc, _seconds([r["date"] for r in rc], t0))]
    positions = fetch("position", key)
    order = [(float(t), index[r["driver_number"]], int(r["position"])) for r, t in
             zip(positions, _seconds([r["date"] for r in positions], t0))
             if r["driver_number"] in index and r.get("position") and t <= end_s]
    stints: dict[int, list] = {}
    for s in fetch("stints", key):
        if s["driver_number"] in index and s.get("lap_start"):
            stints.setdefault(index[s["driver_number"]], []).append(
                [int(s["lap_start"]), str(s.get("compound") or "?")[:1].upper(), int(s.get("tyre_age_at_start") or 0)])
    pit = fetch("pit", key)
    pits = [[round(float(t), 1), index[r["driver_number"]], round(float(r.get("lane_duration") or r.get("pit_duration") or 0), 1)]
            for r, t in zip(pit, _seconds([r["date"] for r in pit], t0)) if r["driver_number"] in index]

    header = {
        "key": session["session_key"], "year": session["year"], "name": meeting_name,
        "session": session["session_name"], "circuit": session.get("circuit_short_name"),
        "date": str(session["date_start"])[:10], "t0": -LEAD_S, "end": round(end_s, 1),
        "drivers": [{
            "n": n, "code": seen[n].get("name_acronym") or str(n),
            "name": f"{seen[n].get('first_name') or ''} {seen[n].get('last_name') or ''}".strip() or str(n),
            "team": seen[n].get("team_name") or "", "colour": "#" + (seen[n].get("team_colour") or "888888"),
            "out": stopped_at(grid[i], -LEAD_S),
            "laps": _lap_rows(laps[laps["driver_number"] == n], "lap_number", "t", "lap_duration"),
            "stints": sorted(stints.get(i, [])),
        } for i, n in enumerate(nums)],
        "track": track, "order": order_events(order, 0.0), "pits": pits,
        "flags": flag_periods([m for m in messages if m[0] > -LEAD_S], end_s),
        "gaps": _gaps(fetch("intervals", key), t0, index, end_s),
    }
    return header, grid


def _lap_rows(laps: pd.DataFrame, number: str, start: str, duration: str) -> list[list]:
    """[lap, start time, lap time or None] for each lap that has a start time."""
    rows = []
    for n, t, d in zip(laps[number], laps[start], pd.to_numeric(laps[duration], errors="coerce")):
        if pd.notna(t):
            rows.append([int(n), round(float(t), 1), round(float(d), 3) if pd.notna(d) else None])
    return sorted(rows)


def _outline(laps: pd.DataFrame, by_driver: dict) -> list[list[int]]:
    """The circuit as [x, y] points: the quickest lap that has a dense position trace."""
    for lap in laps.sort_values("dur").head(30).itertuples():
        car = by_driver.get(lap.driver_number)
        if car is None:
            continue
        pts = car[(car["t"] >= lap.t) & (car["t"] <= lap.t + lap.dur) & ~((car["x"] == 0) & (car["y"] == 0))].sort_values("t")
        if len(pts) > lap.dur * 2 and pts["t"].diff().max() < 1.5:
            return pts[["x", "y"]].round().astype(int).drop_duplicates().to_numpy().tolist()
    raise ValueError("no clean lap for the circuit outline")


def _gaps(rows: list[dict], t0: pd.Timestamp, index: dict, end_s: float) -> dict:
    """Gap to the leader every 4 s, in hundredths of a second; -k means k laps down; None unknown."""
    n = int(end_s // GAP_STEP_S) + 1
    out = [[None] * n for _ in index]
    if rows:
        for r, t in zip(rows, _seconds([r["date"] for r in rows], t0)):
            slot = int(round(t / GAP_STEP_S))
            if r["driver_number"] not in index or not 0 <= slot < n:
                continue
            gap = r.get("gap_to_leader")
            if isinstance(gap, str):        # "+1 LAP"
                digits = "".join(c for c in gap if c.isdigit())
                gap = -int(digits) if digits else None
            elif gap is not None:
                gap = int(round(float(gap) * 100))
            out[index[r["driver_number"]]][slot] = gap
    return {"dt": GAP_STEP_S, "v": out}


# ── From a loaded dashboard session ──────────────────────────────────────────

def from_session(session, laps_df: pd.DataFrame, messages=(), colour=lambda team: "#888888", race: bool = True) -> tuple[dict, np.ndarray]:
    """
    Build a replay from a FastF1 or free-API `session` whose telemetry is loaded.

    `messages` are race control (session seconds, message, flag) rows and `colour` maps a team to
    its livery colour. Outside races the order is by best lap so far, and gaps are to that lap.
    Raises ValueError when there are no positions.
    """
    laps = laps_df.copy()
    for col, name in (("LapStartTime", "start"), ("Time", "stop"), ("LapTime", "dur"), ("PitInTime", "pin"), ("PitOutTime", "pout")):
        laps[name] = pd.to_timedelta(laps[col], errors="coerce").dt.total_seconds() if col in laps else np.nan
    laps["num"] = laps["DriverNumber"].astype(str) if "DriverNumber" in laps else laps["Driver"].astype(str)
    laps = laps.dropna(subset=["LapNumber"]).sort_values(["num", "LapNumber"])
    first = laps[laps["LapNumber"] == 1]["start"] if race else laps["start"]
    zero = float(first.min()) if first.notna().any() else float(laps["start"].min())
    if not np.isfinite(zero):
        raise ValueError("no lap start times")
    for name in ("start", "stop", "pin", "pout"):
        laps[name] -= zero
    end_s = float(np.nanmax([laps["stop"].max(), laps["start"].max()])) + TAIL_S

    nums, tracks, cars = [], [], {}
    grid_t = np.arange(-LEAD_S, end_s, STEP_S)
    for num in session.drivers:
        pos = session.pos_data[num] if num in session.pos_data else None
        if pos is None or len(pos) < 10 or not (laps["num"] == str(num)).any():
            continue
        car = pd.DataFrame({"t": pos["SessionTime"].dt.total_seconds().to_numpy() - zero,
                            "x": pos["X"].to_numpy(dtype=float), "y": pos["Y"].to_numpy(dtype=float)})
        nums.append(str(num))
        cars[str(num)] = car
        tracks.append(resample(car["t"].to_numpy(), car["x"].to_numpy(), car["y"].to_numpy(), grid_t))
    if not nums:
        raise ValueError("no positions")
    grid = np.stack(tracks)
    index = {n: i for i, n in enumerate(nums)}
    laps = laps[laps["num"].isin(index)]
    clean = laps[laps["dur"].notna() & laps["start"].notna() & laps["pin"].isna() & laps["pout"].isna()]
    track = _outline(clean.assign(t=clean["start"], driver_number=clean["num"])[["t", "dur", "driver_number"]], cars)

    infos = {n: session.get_driver(n) for n in nums}
    if race:
        slots = {n: pd.to_numeric(infos[n].get("GridPosition"), errors="coerce") for n in nums}
        order, gaps = _race_order(laps, index, end_s, {n: int(p) for n, p in slots.items() if p > 0})
    else:
        order, gaps = _best_lap_order(laps, index, end_s)
    drivers = []
    for i, num in enumerate(nums):
        info, mine = infos[num], laps[laps["num"] == num]
        team = str(info.get("TeamName") or "")
        stints = []
        if "Compound" in mine:
            keys = mine["Stint"] if "Stint" in mine and mine["Stint"].notna().any() else mine["Compound"]
            for lap in mine[keys.ne(keys.shift())].itertuples():
                age = getattr(lap, "TyreLife", None)
                stints.append([int(lap.LapNumber), str(lap.Compound or "?")[:1].upper(), max(0, int(age) - 1) if pd.notna(age) else 0])
        drivers.append({
            "n": num, "code": str(info.get("Abbreviation") or num), "name": str(info.get("FullName") or info.get("Abbreviation") or num),
            "team": team, "colour": colour(team), "out": stopped_at(grid[i], -LEAD_S) if race else None,
            "laps": _lap_rows(mine, "LapNumber", "start", "dur"), "stints": stints})
    pits = []
    for num, mine in laps.groupby("num"):
        for pin, pout in zip(mine["pin"], mine["pout"].shift(-1)):
            if race and pd.notna(pin) and pd.notna(pout) and 0 < pout - pin < 3600:
                pits.append([round(float(pout), 1), index[num], round(float(pout - pin), 1)])
    header = {"race": race, "t0": -LEAD_S, "end": round(end_s, 1), "drivers": drivers, "track": track, "order": order,
              "pits": sorted(pits), "gaps": gaps,
              "flags": flag_periods([(t - zero, m, f) for t, m, f in messages if t - zero > -LEAD_S], end_s)}
    return header, grid


def _held(events: list[list], cars: int, end_s: float) -> dict:
    """Gap grid from [time, driver, value] events, each value held until the next one."""
    n = int(end_s // GAP_STEP_S) + 1
    out = [[None] * n for _ in range(cars)]
    for t, k, value in sorted(events, key=lambda e: e[0]):
        slot = max(0, int(np.ceil(t / GAP_STEP_S)))
        out[k][slot:] = [value] * max(0, n - slot)
    return {"dt": GAP_STEP_S, "v": out}


def _race_order(laps: pd.DataFrame, index: dict, end_s: float, slots: dict) -> tuple[list, dict]:
    """Order and gaps to the leader, both known at the end of each lap."""
    done = laps.dropna(subset=["stop"])
    lead = done.groupby("LapNumber")["stop"].min().sort_index()
    crossed = lead.to_numpy()
    rows, events = [], []
    for num, lap, stop, pos in zip(done["num"], done["LapNumber"], done["stop"], done.get("Position", pd.Series(np.nan, done.index))):
        if pd.notna(pos):
            rows.append((float(stop), index[num], int(pos)))
        behind = int(np.searchsorted(crossed, stop, side="right")) - int(np.searchsorted(lead.index, lap)) - 1
        events.append([float(stop), index[num], -behind if behind > 0 else int(round((stop - lead[lap]) * 100))])
    first = laps[laps["LapNumber"] == 1].sort_values("stop")["num"].tolist()
    start = sorted(first, key=lambda n: slots.get(n) or 99)      # stable: no grid slot keeps the lap 1 order, at the back
    return order_events([(0.0, index[n], i + 1) for i, n in enumerate(start)] + rows, 0.0), _held(events, len(index), end_s)


def _best_lap_order(laps: pd.DataFrame, index: dict, end_s: float) -> tuple[list, dict]:
    """Practice and qualifying: order and gaps by the best lap set so far."""
    best, order, events = {}, [], []
    done = laps.dropna(subset=["stop", "dur"]).sort_values("stop")
    for num, stop, dur in zip(done["num"], done["stop"], done["dur"]):
        k = index[num]
        if dur >= best.get(k, np.inf):
            continue
        best[k] = dur
        ranked = sorted(best, key=best.get)
        order += [[round(float(stop), 1), d, i + 1] for i, d in enumerate(ranked)]
        events += [[float(stop), d, int(round((best[d] - best[ranked[0]]) * 100))] for d in ranked]
    return order, _held(events, len(index), end_s)

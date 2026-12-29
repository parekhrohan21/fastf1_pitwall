"""
Build the replay files for the GitHub Pages app from OpenF1 (issue #224).

    python scripts/build_replays.py OUT_DIR [--years 2026 2025] [--max 10]

Writes OUT_DIR/<session_key>.bin for each finished Race and Sprint that is missing, newest
first, then OUT_DIR/index.json. Running it again only adds what is missing, so the weekly
GitHub Action picks up each new race by itself.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.data import replay  # noqa: E402

API = "https://api.openf1.org/v1/"
CIRCUITS = "https://api.multiviewer.app/api/v1/circuits/"
FIRST_YEAR = 2023
_last_call = 0.0


def fetch(endpoint: str, query: str) -> list[dict]:
    """One OpenF1 request, at most 2.5 a second, retried when the service is busy."""
    global _last_call
    for attempt in range(6):
        time.sleep(max(0.0, _last_call + 0.4 - time.monotonic()))
        _last_call = time.monotonic()
        try:
            r = requests.get(f"{API}{endpoint}?{query}", timeout=90)
        except requests.RequestException as e:
            print(f"    {endpoint}: {type(e).__name__}, retrying", flush=True)
            time.sleep(3 * (attempt + 1))
            continue
        if r.status_code == 404:        # OpenF1's answer for "no rows"
            return []
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(5 * (attempt + 1))
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError(f"OpenF1 did not answer: {endpoint}?{query}")


def corners(circuit: int, year: int) -> list[list] | None:
    """Official corners as [number, letter, x, y] from MultiViewer; [] if it has none, None to try again next time."""
    try:
        r = requests.get(f"{CIRCUITS}{circuit}/{year}", timeout=30, headers={"User-Agent": "Mozilla/5.0"})
        if r.status_code == 404:
            return []
        r.raise_for_status()
        return [[c["number"], c.get("letter") or "", round(c["trackPosition"]["x"]), round(c["trackPosition"]["y"])]
                for c in r.json().get("corners") or []]
    except (requests.RequestException, ValueError, KeyError) as e:
        print(f"    corners {circuit}/{year}: {e!r}", flush=True)
        return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path)
    ap.add_argument("--years", type=int, nargs="*")
    ap.add_argument("--max", type=int, default=10, help="most new replays to build in one run")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    index_file = args.out / "index.json"
    index = {e["key"]: e for e in json.loads(index_file.read_text())["races"]} if index_file.exists() else {}
    now = datetime.now(timezone.utc)
    years = args.years or range(now.year, FIRST_YEAR - 1, -1)
    built = 0
    failed = []

    def save() -> None:
        races = sorted(index.values(), key=lambda e: (e["date"], e["session"] == "Race"), reverse=True)
        index_file.write_text(json.dumps({"v": replay.VERSION, "races": races}, separators=(",", ":"), ensure_ascii=False))

    for year in sorted(years, reverse=True):
        names = {m["meeting_key"]: m["meeting_name"] for m in fetch("meetings", f"year={year}")}
        sessions = [s for s in fetch("sessions", f"year={year}")
                    if s["session_name"] in ("Race", "Sprint") and not s.get("is_cancelled")
                    and datetime.fromisoformat(s["date_end"]) < now - timedelta(hours=3)]
        for s in sessions:      # races from before corners were stored, or when MultiViewer did not answer
            entry = index.get(s["session_key"])
            if entry and entry.get("corners") is None:
                entry["corners"] = corners(s["circuit_key"], year)
        save()
        for s in sorted(sessions, key=lambda s: s["date_start"], reverse=True):
            key = s["session_key"]
            path = args.out / f"{key}.bin"
            if (path.exists() and key in index) or built >= args.max:
                continue
            title = f"{year} {names.get(s['meeting_key'], s['location'])} {s['session_name']}"
            try:
                header, grid = replay.from_openf1(s, fetch, names.get(s["meeting_key"], s["location"]))
            except (ValueError, KeyError) as e:
                print(f"skip  {title}: {e!r}", flush=True)
                failed.append(title)
                continue
            path.write_bytes(replay.encode(header, grid))
            index[key] = {
                "key": key, "year": year, "name": header["name"], "session": header["session"],
                "circuit": header["circuit"], "country": s.get("country_name"), "date": header["date"],
                "laps": max((d["laps"][-1][0] for d in header["drivers"] if d["laps"]), default=0),
                "kb": round(path.stat().st_size / 1024),
                "track": header["track"][::4],      # small outline for the race card
            }
            index[key]["corners"] = corners(s["circuit_key"], year)
            built += 1
            save()          # after every race, so an interrupted run keeps its work
            print(f"built {title}: {index[key]['kb']} KB", flush=True)
    print(f"{built} built, {len(index)} in the index, {len(failed)} skipped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

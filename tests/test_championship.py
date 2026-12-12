"""Unit tests for Issue #214: championship progression, session swing and title scenarios (no network)."""
from types import SimpleNamespace

import pandas as pd
import pytest

import src.data.loader as loader
from src.charts.plotly import build_points_progression_fig
from src.data.loader import (
    CHAMP_NO_POINTS, ChampFetchError, _apply_adjustments, _champ_contention, _champ_event_max, _champ_max_left,
    _champ_points, _cumulative_points, _earliest_clinch, _events_left, _leader_requirement, _load_championship_state,
    _load_session_swing, _magic_number, _next_event_scenarios, _openf1_swing,
)

RACE, SPRINT = {"round": 9, "event": "X", "kind": "Race"}, {"round": 9, "event": "X", "kind": "Sprint"}


def _table(*entries):
    """Standings rows from (label, points, wins)."""
    return [{"id": n.lower(), "label": n, "name": n, "team": n, "points": float(p), "wins": w} for n, p, w in entries]


def _status(rows, left, year=2025, table="drivers"):
    return {r["label"]: r["status"] for r in _champ_contention(rows, left, year, table)}


# ── Points ──
@pytest.mark.parametrize("year, kind, pos, pts", [
    (2025, "Race", 1, 25), (2025, "Race", 10, 1), (2025, "Race", 11, 0),
    (2025, "Sprint", 1, 8), (2025, "Sprint", 8, 1), (2025, "Sprint", 9, 0),
    (2021, "Sprint", 1, 3), (2021, "Sprint", 3, 1), (2021, "Sprint", 4, 0),
])
def test_points_tables(year, kind, pos, pts):
    assert _champ_points(year, kind, pos) == pts


def test_event_maximum_by_season_and_table():
    assert [_champ_event_max(y, "Race") for y in (2018, 2019, 2024, 2025)] == [25, 26, 26, 25]
    assert _champ_event_max(2025, "Race", "constructors") == 43
    assert _champ_event_max(2024, "Race", "constructors") == 44
    assert [_champ_event_max(y, "Sprint", "constructors") for y in (2021, 2022)] == [5, 15]
    assert _champ_max_left(2025, [SPRINT, RACE, RACE]) == 58


# ── Contention ──
def test_contention_before_abu_dhabi_2025():
    # Official standings after Qatar 2025, one race left
    rows = _table(("NOR", 408, 7), ("VER", 396, 7), ("PIA", 392, 7), ("RUS", 309, 2))
    assert _status(rows, [RACE]) == {"NOR": "leader", "VER": "alive", "PIA": "alive", "RUS": "out"}


def test_sprint_points_keep_a_driver_alive():
    rows = _table(("AAA", 100, 3), ("BBB", 70, 1))
    assert _status(rows, [RACE])["BBB"] == "out"
    assert _status(rows, [SPRINT, RACE])["BBB"] == "alive"


def test_tie_is_decided_on_wins():
    # BBB can only draw level on 100 points
    assert _status(_table(("AAA", 100, 3), ("BBB", 75, 1)), [RACE]) == {"AAA": "champion", "BBB": "out"}
    assert _status(_table(("AAA", 100, 3), ("BBB", 75, 2)), [RACE]) == {"AAA": "leader", "BBB": "countback"}


def test_sprint_win_does_not_count_for_the_tie():
    assert _status(_table(("AAA", 100, 3), ("BBB", 92, 2)), [SPRINT])["BBB"] == "out"


def test_out_when_anyone_is_unreachable_not_only_the_leader():
    rows = _table(("AAA", 100, 0), ("BBB", 100, 5), ("CCC", 75, 1))
    assert _status(rows, [RACE])["CCC"] == "out"


def test_champion_when_the_season_is_over():
    assert _status(_table(("AAA", 423, 7), ("BBB", 421, 8)), []) == {"AAA": "champion", "BBB": "out"}
    assert _champ_contention([], [RACE], 2025) == []


# ── What the leader needs ──
def _rows(entries, left, year=2025, table="drivers"):
    return _champ_contention(_table(*entries), left, year, table)


def test_norris_needed_third_in_abu_dhabi():
    rows = _rows([("NOR", 408, 7), ("VER", 396, 7), ("PIA", 392, 7)], [RACE])
    assert _leader_requirement(rows, [RACE], 2025) == {"finish": 3}


def test_requirement_counts_sprints():
    # 12 ahead: second place everywhere loses 7 in the race and 1 in the sprint
    left = [SPRINT, RACE]
    assert _leader_requirement(_rows([("AAA", 100, 5), ("BBB", 91, 0)], left), left, 2025) == {"finish": 2}
    assert _leader_requirement(_rows([("AAA", 100, 5), ("BBB", 93, 0)], left), left, 2025) == {"race_wins": 0, "sprint_wins": 1}


def test_requirement_in_wins_and_level_on_points():
    left = [RACE] * 3
    assert _leader_requirement(_rows([("AAA", 100, 5), ("BBB", 90, 5)], left), left, 2025) == {"race_wins": 1, "sprint_wins": 0}
    level = _rows([("AAA", 100, 1), ("BBB", 100, 1)], [RACE])
    assert _leader_requirement(level, [RACE], 2025) == {"finish": 1}


def test_fastest_lap_point_can_make_winning_everything_insufficient():
    rows = _rows([("AAA", 100, 0), ("BBB", 108, 0)], [RACE], 2023)
    rows = [{**rows[0], "status": "leader"}, {**rows[1], "status": "alive"}]
    # 125 against 108 + 18 + fastest lap
    assert _leader_requirement(rows, [RACE], 2023) == {"impossible": True}


def test_no_requirement_once_decided():
    assert _leader_requirement(_rows([("AAA", 100, 3), ("BBB", 50, 1)], [RACE]), [RACE], 2025) is None
    assert _leader_requirement([], [RACE], 2025) is None


# ── Next event ──
def test_next_event_table_for_abu_dhabi_2025():
    rows = _rows([("NOR", 408, 7), ("VER", 396, 7), ("PIA", 392, 7)], [RACE])
    need = {s["finish"]: s["rivals"] for s in _next_event_scenarios(rows, [RACE], 2025)}
    assert need[1] == need[3] == {"ver": 1, "pia": 1}
    assert need[4] == {"ver": 2, "pia": 1}
    # No points: 408. VER P4 ties on 408 with equal wins, which is not safe, so P5
    assert need[CHAMP_NO_POINTS] == {"ver": 5, "pia": 3}


def test_next_event_empty_when_the_title_cannot_be_won_there():
    left = [RACE] * 5
    rows = _rows([("AAA", 100, 3), ("BBB", 90, 1)], left)
    assert _next_event_scenarios(rows, left, 2025) == []


def test_next_event_sprint_uses_sprint_points_only():
    left = [SPRINT, RACE]
    rows = _rows([("AAA", 100, 3), ("BBB", 70, 1)], left)
    need = {s["finish"]: s["rivals"]["bbb"] for s in _next_event_scenarios(rows, left, 2025)}
    assert need[1] == 1                         # 108 against 70 + 7 + 25
    assert 9 not in need and 10 not in need      # those places score nothing in a sprint
    assert need[CHAMP_NO_POINTS] == 4            # ties on 70 + 5 + 25 = 100, with 2 wins to 3


def test_scenarios_agree_with_contention():
    # Play every leader / rival result out and compare with the contention status afterwards
    left = [RACE, SPRINT]
    start = [("AAA", 100, 3), ("BBB", 88, 2)]
    need = {s["finish"]: s["rivals"]["bbb"] for s in _next_event_scenarios(_rows(start, left), left, 2025)}
    for a in range(1, CHAMP_NO_POINTS + 1):
        for b in range(1, CHAMP_NO_POINTS + 1):
            if a == b:
                continue
            after = _table(("AAA", 100 + _champ_points(2025, "Race", a), 3 + (a == 1)),
                           ("BBB", 88 + _champ_points(2025, "Race", b), 2 + (b == 1)))
            won = _status(after, [SPRINT])["BBB"] == "out"
            assert won == (a in need and b >= need[a]), (a, b)


def test_earliest_clinch_and_magic_number():
    left = [{"round": r, "event": f"GP{r}", "kind": "Race"} for r in (20, 21, 22, 23)]
    rows = _rows([("AAA", 300, 9), ("BBB", 270, 2)], left)
    # After round 21: 350 against 270 + 50
    assert _earliest_clinch(rows, left, 2025)["round"] == 21
    # 270 + 100 - 300 = 70 draws level; AAA has 9 wins to at most 6, so level is enough
    assert _magic_number(rows, left, 2025)["points"] == 70
    tied = _rows([("AAA", 300, 4), ("BBB", 270, 2)], left)
    assert _magic_number(tied, left, 2025)["points"] == 71
    assert _magic_number(_rows([("AAA", 300, 9), ("BBB", 100, 2)], left), left, 2025) is None


# ── Baseline by session ──
SCHED = pd.DataFrame([
    {"RoundNumber": r, "EventName": f"GP{r}", "EventDate": pd.Timestamp(f"2025-0{r}-10"),
     "EventFormat": "sprint_qualifying" if r == 2 else "conventional",
     **{f"Session{i + 1}": n for i, n in enumerate(
         ("Practice 1", "Sprint Qualifying", "Sprint", "Qualifying", "Race") if r == 2
         else ("Practice 1", "Practice 2", "Practice 3", "Qualifying", "Race"))}}
    for r in (1, 2, 3)
])


def _item(code, team, pts):
    return {"Driver": {"driverId": code.lower(), "code": code, "familyName": code}, "Constructor": {"constructorId": team.lower(), "name": team},
            "points": str(pts)}


@pytest.fixture
def season(monkeypatch):
    """Three rounds with a sprint at round 2; returns the dict of published rounds so tests can edit it."""
    tables = {1: (("AAA", 25, 1), ("BBB", 18, 0)), 2: (("BBB", 51, 1), ("AAA", 50, 1)), 3: ()}
    sprint = [_item("BBB", "T2", 8), _item("AAA", "T1", 7)]
    monkeypatch.setattr(loader, "load_schedule", lambda y: SCHED)
    monkeypatch.setattr(loader, "_fetch_champ_standings",
                        lambda y, r, s: {"drivers": _table(*tables[r]), "constructors": []})
    monkeypatch.setattr(loader, "_fetch_champ_results", lambda y, r, k, s: sprint if (r, k) == (2, "Sprint") else [])
    return tables


@pytest.mark.parametrize("session, points, done, left", [
    ("Practice 1", [25, 18], (), 3), ("Sprint Qualifying", [25, 18], (), 3),
    ("Sprint", [32, 26], ("Sprint",), 2), ("Qualifying", [32, 26], ("Sprint",), 2),
    ("Race", [51, 50], ("Sprint", "Race"), 1),
])
def test_baseline_follows_the_loaded_session(season, session, points, done, left):
    state = _load_championship_state(2025, 2, session)
    assert [r["points"] for r in state["drivers"]] == points
    assert state["done"] == done and len(state["left"]) == left and not state["pending"]


def test_unpublished_race_stays_to_come(season):
    state = _load_championship_state(2025, 3, "Race")
    assert state["pending"] and state["full_round"] == 2
    assert [(e["round"], e["kind"]) for e in state["left"]] == [(3, "Race")]


def test_baseline_edge_rounds(season):
    assert _load_championship_state(2025, 1, "Qualifying")["drivers"] == []
    assert _load_championship_state(2025, 99, "Race") is None
    assert _load_championship_state(2025, None, "Race") is None


def test_events_left_puts_the_sprint_before_its_race():
    assert [(e["round"], e["kind"]) for e in _events_left(SCHED, 2)] == [(2, "Sprint"), (2, "Race"), (3, "Race")]


# ── Session swing ──
def test_swing_falls_back_to_jolpica(season, monkeypatch):
    monkeypatch.setattr(loader, "_fetch_openf1_feed", lambda *a: [])
    _load_session_swing.clear()
    swing = _load_session_swing("k1", SimpleNamespace(results=None), 2025, 2, "Race")
    assert swing["source"] == "Jolpica"
    assert [(r["label"], r["start"], r["gained"], r["pos_start"], r["pos_current"]) for r in swing["drivers"]] == [
        ("BBB", 26, 25, 2, 1), ("AAA", 32, 18, 1, 2)]
    assert _load_session_swing("k1", SimpleNamespace(results=None), 2025, 2, "Qualifying") is None


def test_openf1_swing_rows():
    feed = [
        {"driver_number": 4, "points_start": 396, "points_current": 408, "position_start": 1, "position_current": 1},
        {"driver_number": 1, "points_start": None, "points_current": 25, "position_start": None, "position_current": 2},
        {"driver_number": 7, "points_start": 0, "points_current": 0, "position_start": 21, "position_current": 21},
    ]
    rows = _openf1_swing(feed, {"4": ("NOR", "Lando Norris", "McLaren"), "1": ("VER", "Max Verstappen", "Red Bull Racing")})
    assert [(r["label"], r["gained"], r["pos_start"]) for r in rows] == [("NOR", 12, 1), ("VER", 25, None)]


# ── Progression ──
SCORES = pd.DataFrame([
    {"Round": r, "Event": f"GP{r}", "Kind": k, "drivers": d, "DriverLabel": d.upper(), "constructors": "t1", "TeamLabel": "T1", "Points": float(p)}
    for r, k, d, p in ((1, "Race", "aaa", 25), (1, "Race", "bbb", 18), (2, "Sprint", "aaa", 8), (2, "Race", "aaa", 10),
                       (2, "Race", "bbb", 25), (3, "Race", "bbb", 25), (4, "Race", "aaa", 25))
])


def test_cumulative_points_include_sprints():
    cum = _cumulative_points(SCORES, "drivers", 4)
    assert cum["aaa"].tolist() == [25, 43, 43, 68] and cum["bbb"].tolist() == [18, 43, 68, 68]
    assert _cumulative_points(SCORES, "constructors", 2)["t1"].tolist() == [43, 86]


def test_cumulative_points_stop_at_the_loaded_session():
    assert _cumulative_points(SCORES, "drivers", 1, ("Sprint",))["aaa"].tolist() == [25, 33]
    assert _cumulative_points(SCORES, "drivers", 0).empty


def test_deduction_is_pinned_to_its_round():
    cum = _cumulative_points(SCORES, "drivers", 4)
    asked = []

    def official(rnd):
        asked.append(rnd)
        return {"aaa": cum.at[rnd, "aaa"] - (15 if rnd >= 3 else 0), "bbb": cum.at[rnd, "bbb"]}

    fixed, found = _apply_adjustments(cum, 4, official)
    assert found == [{"id": "aaa", "round": 3, "points": -15.0}]
    assert fixed["aaa"].tolist() == [25, 43, 28, 53] and fixed["bbb"].equals(cum["bbb"])
    assert len(asked) == len(set(asked))


def test_matching_totals_need_one_check_only():
    cum, asked = _cumulative_points(SCORES, "drivers", 4), []
    same, found = _apply_adjustments(cum, 4, lambda r: asked.append(r) or cum.loc[r].to_dict())
    assert found == [] and asked == [4] and same.equals(cum)


def test_failed_request_raises_and_is_not_cached(monkeypatch):
    loader._fetch_champ_table.clear()
    monkeypatch.setattr(loader, "_free_api_get_json", lambda *a, **k: None)
    with pytest.raises(ChampFetchError):
        loader._fetch_champ_table(2025, 1, "drivers", True)
    reply = {"MRData": {"StandingsTable": {"StandingsLists": [{"DriverStandings": [{**_item("AAA", "T1", 25), "wins": "1"}]}]}}}
    monkeypatch.setattr(loader, "_free_api_get_json", lambda *a, **k: reply)
    assert loader._fetch_champ_table(2025, 1, "drivers", True)[0]["points"] == 25


# ── Chart ──
def test_progression_figure():
    cum = _cumulative_points(SCORES, "drivers", 4)
    fig = build_points_progression_fig(cum, {"aaa": "AAA", "bbb": "BBB"}, {1: "GP1"}, {"aaa": "#ff8700", "bbb": "#FF8700"},
                                       [{"id": "aaa", "round": 3, "points": -15.0}])
    assert len(fig.data) == 2 and {t.line.dash for t in fig.data} == {"solid", "dash"}
    texts = [a.text for a in fig.layout.annotations]
    assert "<b>AAA</b>" in texts and "<b>BBB</b>" in texts and "-15 pts" in texts
    ends = [a.y for a in fig.layout.annotations if a.text.startswith("<b>")]
    assert ends[0] != ends[1]   # both finish on 68 points; the labels are pushed apart
    assert build_points_progression_fig(None, {}, {}, {}) is None

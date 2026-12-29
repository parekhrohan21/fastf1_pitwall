"""Tests for the constructor logo addresses used in the driver banner."""
import pytest

from src.data.loader import _team_logo

NEW = "https://media.formula1.com/image/upload/c_fit,h_90,w_330/q_auto/common/f1/"
OLD = "https://media.formula1.com/content/dam/fom-website/teams/"


@pytest.mark.parametrize("team, slug", [
    ("Red Bull Racing", "redbullracing"), ("Ferrari", "ferrari"), ("McLaren", "mclaren"), ("Mercedes", "mercedes"),
    ("Aston Martin", "astonmartin"), ("Haas F1 Team", "haas"), ("Williams", "williams"), ("Alpine", "alpine"),
    ("Racing Bulls", "racingbulls"), ("RB F1 Team", "racingbulls"), ("Audi", "audi"), ("Cadillac", "cadillac"),
])
def test_every_2026_team_has_a_logo_for_both_themes(team, slug):
    assert _team_logo(team, 2026) == f"{NEW}2026/{slug}/2026{slug}logowhite.webp"
    assert _team_logo(team, 2026, dark=False) == f"{NEW}2026/{slug}/2026{slug}logoblack.webp"


def test_2024_logos_are_the_same_in_both_themes():
    assert _team_logo("RB", 2024) == _team_logo("RB", 2024, dark=False) == f"{NEW}2024/rb/2024rblogo.webp"
    assert _team_logo("Kick Sauber", 2024) == f"{NEW}2024/kicksauber/2024kicksauberlogo.webp"


def test_older_seasons_use_the_old_path():
    assert _team_logo("Haas F1 Team", 2023) == OLD + "2023/haas-f1-team-logo.png"
    assert _team_logo("Alfa Romeo Racing", 2019) == OLD + "2019/alfa-romeo-racing-logo.png"
    assert _team_logo("Alfa Romeo", 2023) == OLD + "2023/alfa-romeo-logo.png"
    assert _team_logo("Toro Rosso", 2019) == OLD + "2019/toro-rosso-logo.png"


def test_no_logo_rather_than_a_broken_link():
    for team, year in [("Ferrari", 2018), ("Sauber", 2018), ("Unknown", 2026), ("", 2026), ("Renault", 2026)]:
        assert _team_logo(team, year) == ""

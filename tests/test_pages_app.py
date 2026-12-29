"""Tests for the static web app in web/ that GitHub Pages serves (#224)."""
import json
import re
from pathlib import Path

from src.data import replay

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


def _text(name):
    return (WEB / name).read_text(encoding="utf-8")


def test_every_file_the_page_and_the_worker_name_exists():
    named = re.findall(r'(?:src|href)="([^"#:]+)"', _text("index.html"))
    named += json.loads(re.search(r"FILES = (\[.*?\]);", _text("sw.js"), re.S).group(1))
    named += [i["src"] for i in json.loads(_text("manifest.json"))["icons"]]
    assert len(named) > 12
    assert [n for n in named if n != "./" and not (WEB / n).exists()] == []


def test_the_app_works_from_a_sub_path_and_loads_nothing_from_other_sites():
    m = json.loads(_text("manifest.json"))
    assert m["start_url"] == m["scope"] == "./"
    for name in ("index.html", "app.js", "onboard.js", "replay.js", "sw.js", "app.css", "replay.css"):
        assert not re.search(r'(?:src|url|fetch|import)\s*[=(]\s*["\']?(?:https?:|/)', _text(name)), name
    assert "default-src 'self'" in _text("index.html")


def test_player_reads_the_version_and_markers_the_writer_uses():
    js = _text("replay.js")
    assert f"head.v !== {replay.VERSION}" in js and f"EMPTY = {replay.EMPTY}" in js


def test_data_credit_and_licence_are_shown():
    page = _text("index.html")
    assert "openf1.org" in page and "by-nc-sa/4.0" in page and "not affiliated with Formula 1" in page


def test_the_player_gets_the_onboard_view_first_everywhere():
    """replay.js uses PitWallOnboard, so the page, the worker and the dashboard must all load it, and first."""
    from src.ui import components

    page = _text("index.html")
    assert page.index('src="onboard.js"') < page.index('src="replay.js"')
    assert '"onboard.js"' in _text("sw.js")
    _, js = components._replay_player()
    assert js.index("const PitWallOnboard") < js.index("const PitWallReplay") and "</script" not in js

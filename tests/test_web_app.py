"""Tests for the installable web app: manifest, icons, Streamlit config and hosting files (#223)."""
import json
import re
import tomllib
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"


def _manifest():
    return json.loads((STATIC / "manifest.json").read_text(encoding="utf-8"))


def test_manifest_can_be_installed():
    m = _manifest()
    assert m["name"] and m["short_name"] == "Pit Wall" and m["display"] == "standalone"
    # Relative to app/static/, so the app root is two levels up, also under a sub-path
    assert m["start_url"] == m["scope"] == "../../"
    assert "shortcuts" not in m      # the app reads no query parameters, so shortcuts would do nothing


def test_manifest_icons_exist_at_their_declared_size():
    icons = _manifest()["icons"]
    assert {i["purpose"] for i in icons} == {"any", "maskable"}
    for icon in icons:
        with Image.open(STATIC / icon["src"]) as im:
            assert f"{im.width}x{im.height}" == icon["sizes"] and im.format == "PNG"


def test_maskable_icon_fills_the_square():
    with Image.open(STATIC / "icon-maskable-512.png") as im:
        rgb = im.convert("RGB")
        assert all(max(rgb.getpixel(p)) < 40 for p in [(0, 0), (511, 0), (0, 511), (511, 511), (20, 20)])


def test_streamlit_config_for_hosting():
    cfg = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    assert cfg["server"]["enableStaticServing"] is True      # without it the manifest is a 404
    assert cfg["client"]["toolbarMode"] == "viewer" and cfg["browser"]["gatherUsageStats"] is False
    assert not re.search(r"password|token|secret\s*=", (ROOT / ".streamlit" / "config.toml").read_text().lower())


def test_page_links_to_served_files_not_embedded_data():
    src = (ROOT / "src" / "ui" / "styles.py").read_text(encoding="utf-8")
    assert 'asset("manifest.json")' in src and 'asset("icon-192.png")' in src
    assert "data:image/png;base64" not in src and "data:application/manifest" not in src


def test_docker_image_uses_the_hosts_port_and_reports_health():
    docker = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "--server.port=${PORT:-8501}" in docker and "HEALTHCHECK" in docker and "/_stcore/health" in docker
    ignored = (ROOT / ".dockerignore").read_text(encoding="utf-8").split()
    assert ".streamlit/secrets.toml" in ignored and "static" not in ignored and ".streamlit" not in ignored

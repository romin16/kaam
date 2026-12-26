"""Tests for M5 Lotus UI palette, SVG lotus talk button, XSS hygiene, and installable PWA assets."""
from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from kaam.app import create_app
from kaam.config import ROOT, Settings


def test_lotus_palette_svg_and_no_inner_html() -> None:
    css = (ROOT / "static" / "styles.css").read_text(encoding="utf-8").upper()
    for hex_color in ("#FBF6EC", "#1F2150", "#B8336A", "#E8A13A", "#2F6B4F"):
        assert hex_color in css, f"Missing palette color {hex_color}"

    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert "lotus-svg" in html
    assert "manifest.json" in html
    assert 'data-view="pending"' in html
    assert 'data-view="overdue"' in html
    assert 'data-view="done"' in html

    js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    assert "innerHTML" not in js


def test_pwa_manifest_icons_and_service_worker(tmp_path: Path) -> None:
    manifest_path = ROOT / "static" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["display"] == "standalone"
    assert manifest["background_color"].upper() == "#FBF6EC"
    assert manifest["theme_color"].upper() == "#1F2150"
    assert len(manifest["icons"]) >= 2

    for size in ("192", "512"):
        icon = ROOT / "static" / "icons" / f"icon-{size}.png"
        assert icon.is_file()
        assert icon.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

    sw = (ROOT / "static" / "sw.js").read_text(encoding="utf-8")
    assert '"/api/"' in sw

    app = create_app(settings=Settings(sarvam_api_key="test-key", db_path=tmp_path / "kaam.db", artifacts_dir=tmp_path / "art"))
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        assert client.get("/favicon.ico").status_code == 200
        assert client.get("/static/manifest.json").status_code == 200
        assert client.get("/static/sw.js").status_code == 200

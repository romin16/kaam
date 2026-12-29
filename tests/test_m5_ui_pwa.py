"""Tests for dark 3D Lotus UI palette, vendored Three.js, fallback SVG, XSS hygiene, and PWA assets."""
from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from kaam.app import create_app
from kaam.config import ROOT, Settings


def test_dark_lotus_palette_threejs_fallback_and_no_inner_html() -> None:
    css = (ROOT / "static" / "styles.css").read_text(encoding="utf-8").upper()
    for hex_color in ("#07060A", "#FF8FC7", "#B8336A", "#E8A13A", "#5FD39A"):
        assert hex_color in css, f"Missing palette color {hex_color}"
    assert "PREFERS-REDUCED-MOTION" in css

    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert "lotus-canvas" in html
    assert "lotus-svg" in html
    assert "/static/vendor/three.min.js" in html
    assert "/static/lotus3d.js" in html
    assert "latency-label" not in html
    assert "manifest.json" in html
    assert 'data-view="pending"' in html
    assert 'data-view="overdue"' in html
    assert 'data-view="done"' in html

    three_js = ROOT / "static" / "vendor" / "three.min.js"
    assert three_js.is_file() and three_js.stat().st_size > 100_000

    for script_name in ("lotus3d.js", "app.js", "pip.js"):
        js = (ROOT / "static" / script_name).read_text(encoding="utf-8")
        assert "innerHTML" not in js, f"innerHTML found in {script_name}"

    app_js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    assert "latency_ms" not in app_js
    assert "v${task.version}" not in app_js
    assert "createMediaStreamSource" in app_js
    assert "createMediaElementSource" in app_js

    lotus_js = (ROOT / "static" / "lotus3d.js").read_text(encoding="utf-8")
    assert "AdditiveBlending" in lotus_js
    assert "prefers-reduced-motion" in lotus_js
    assert "webglcontextlost" in lotus_js
    assert "KaamLotus3D" in lotus_js


def test_pwa_manifest_icons_and_service_worker(tmp_path: Path) -> None:
    manifest_path = ROOT / "static" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["display"] == "standalone"
    assert manifest["background_color"].upper() == "#07060A"
    assert manifest["theme_color"].upper() == "#07060A"
    assert len(manifest["icons"]) >= 2

    for size in ("192", "512"):
        icon = ROOT / "static" / "icons" / f"icon-{size}.png"
        assert icon.is_file()
        assert icon.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

    sw = (ROOT / "static" / "sw.js").read_text(encoding="utf-8")
    assert '"/api/"' in sw
    assert "kaam-shell-v2" in sw
    assert "/static/vendor/three.min.js" in sw
    assert "/static/lotus3d.js" in sw

    app = create_app(settings=Settings(sarvam_api_key="test-key", db_path=tmp_path / "kaam.db", artifacts_dir=tmp_path / "art"))
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        assert client.get("/favicon.ico").status_code == 200
        assert client.get("/static/vendor/three.min.js").status_code == 200
        assert client.get("/static/lotus3d.js").status_code == 200
        assert client.get("/static/manifest.json").status_code == 200
        assert client.get("/static/sw.js").status_code == 200

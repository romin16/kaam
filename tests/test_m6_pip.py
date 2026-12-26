"""Tests for M6 Document Picture-in-Picture companion module and safe fallback."""
from __future__ import annotations

from kaam.config import ROOT


def test_pip_module_feature_detection_opener_mic_and_no_inner_html() -> None:
    pip_js = (ROOT / "static" / "pip.js").read_text(encoding="utf-8")
    assert "documentPictureInPicture" in pip_js
    assert "window.KaamUI.toggleRecord" in pip_js
    assert "window.KaamUI.approveTask" in pip_js
    assert "pagehide" in pip_js
    assert "innerHTML" not in pip_js

    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert 'id="pip-btn"' in html
    assert "/static/pip.js" in html

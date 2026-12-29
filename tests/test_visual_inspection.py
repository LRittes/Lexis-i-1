"""Automated visual inspection tests for desktop (1280x800) and mobile (390x844)."""

import re
import shutil
import socket
import threading
from pathlib import Path

import httpx
import pytest
from PIL import Image, ImageStat
from werkzeug.serving import make_server

from tutor.web import create_app


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def visual_app_server(tmp_path):
    app = create_app(db_path=tmp_path / "visual.db")
    app.config["TESTING"] = True
    # Complete diagnostic so screenshots capture the rich Today view directly
    store = app.config["STORAGE"]
    store.update_profile(cefr_level="A2+", diagnostic_completed=True, diagnostic_score=3)
    store.record_study_day(today_str="2026-12-28")
    sid = store.create_session("g01_pronouns_be", ["g01_e1"])
    store.record_attempt(sid, "g01_e1", "are", False, False, "grammar", ["he_she_it"])

    port = _find_free_port()
    server = make_server("127.0.0.1", port, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}", app
    finally:
        server.shutdown()
        thread.join(timeout=5)


class TestVisualInspection:
    def test_all_static_assets_and_responsive_css_contract(self, visual_app_server):
        base_url, _app = visual_app_server
        with httpx.Client(base_url=base_url, timeout=10.0) as http:
            html_res = http.get("/")
            assert html_res.status_code == 200
            html = html_res.text

            asset_refs = re.findall(r"""(?:src|href)=["'](/static/[^"']+)["']""", html)
            assert asset_refs, "Expected static asset references in index.html"
            for ref in asset_refs:
                asset_res = http.get(ref)
                assert asset_res.status_code == 200, f"Broken asset: {ref}"
                assert len(asset_res.content) > 100

        css = Path("static/styles.css").read_text(encoding="utf-8")
        assert re.search(r"@media\s*\(\s*max-width\s*:", css), "Expected mobile responsive media query"
        assert ".split-grid" in css
        assert ".recurring-error-list" in css
        assert ".working-models-wrap" in css

    @pytest.mark.skipif(shutil.which("firefox") is None, reason="Firefox binary not installed")
    def test_captures_non_blank_desktop_and_mobile_screenshots(self, visual_app_server, tmp_path):
        from scripts.visual_inspect import DEFAULT_VIEWPORTS, capture_viewport_screenshots

        base_url, _app = visual_app_server
        results = capture_viewport_screenshots(base_url, tmp_path / "shots", viewports=DEFAULT_VIEWPORTS)

        assert set(results.keys()) == {"desktop", "mobile"}
        for name, (expected_w, expected_h) in DEFAULT_VIEWPORTS.items():
            shot_path = Path(results[name]["path"])
            assert shot_path.exists()
            assert results[name]["width"] == expected_w
            assert results[name]["height"] == expected_h
            assert results[name]["is_blank"] is False

            with Image.open(shot_path) as img:
                assert img.size == (expected_w, expected_h)
                stat = ImageStat.Stat(img.convert("RGB"))
                # Verify real rendered UI variance (not a solid blank frame)
                assert max(stat.stddev) > 5.0
                colors = img.convert("RGB").getcolors(maxcolors=50000)
                assert colors is None or len(colors) >= 10

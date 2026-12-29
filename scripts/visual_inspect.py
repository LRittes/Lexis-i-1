"""Headless Firefox visual inspection helper for desktop and mobile viewports."""

import argparse
import os
import shutil
import socket
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Dict, Optional, Tuple

from PIL import Image, ImageStat

DEFAULT_VIEWPORTS: Dict[str, Tuple[int, int]] = {
    "desktop": (1280, 800),
    "mobile": (390, 844),
}


def inspect_image(image_path: Path) -> Dict[str, object]:
    """Return image dimensions and whether the rendered screenshot appears blank."""
    with Image.open(image_path) as img:
        rgb = img.convert("RGB")
        width, height = rgb.size
        stddev = ImageStat.Stat(rgb).stddev
        colors = rgb.getcolors(maxcolors=50000)
        distinct_colors = len(colors) if colors is not None else 50001
        is_blank = max(stddev) < 2.0
    return {
        "path": str(image_path),
        "width": width,
        "height": height,
        "stddev_max": round(max(stddev), 2),
        "distinct_colors": distinct_colors,
        "is_blank": is_blank,
    }


def capture_viewport_screenshots(
    base_url: str,
    output_dir: Path,
    viewports: Optional[Dict[str, Tuple[int, int]]] = None,
    timeout: int = 30,
    cleanup: bool = True,
) -> Dict[str, Dict[str, object]]:
    """Capture headless Firefox screenshots for each configured viewport."""
    firefox_bin = shutil.which("firefox")
    if not firefox_bin:
        raise RuntimeError("Firefox executable not found in PATH.")

    target_dir = Path(output_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    chosen_viewports = viewports or DEFAULT_VIEWPORTS
    results: Dict[str, Dict[str, object]] = {}

    for name, (width, height) in chosen_viewports.items():
        shot_path = target_dir / f"{name}_{width}x{height}.png"
        try:
            with tempfile.TemporaryDirectory(prefix=f"lexis-ff-{name}-") as profile_dir:
                env = {**os.environ, "MOZ_HEADLESS": "1"}
                cmd = [
                    firefox_bin,
                    "--headless",
                    "-no-remote",
                    "-profile",
                    profile_dir,
                    f"--window-size={width},{height}",
                    f"--screenshot={shot_path}",
                    base_url,
                ]
                proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout)
                if proc.returncode != 0 or not shot_path.exists():
                    raise RuntimeError(
                        f"Firefox failed capturing {name} ({width}x{height}): "
                        f"code={proc.returncode} stderr={proc.stderr.strip()}"
                    )
            results[name] = inspect_image(shot_path)
        finally:
            if cleanup and shot_path.exists():
                shot_path.unlink()
    return results


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def main() -> None:
    parser = argparse.ArgumentParser(description="Capture desktop and mobile screenshots of Lexis i+1.")
    parser.add_argument("--out", default="artifacts/visual", help="Output directory for PNG screenshots.")
    parser.add_argument("--keep", action="store_true", help="Keep screenshot PNG files after inspection.")
    args = parser.parse_args()

    from werkzeug.serving import make_server
    from tutor.web import create_app

    with tempfile.TemporaryDirectory(prefix="lexis-visual-db-") as tmp_dir:
        app = create_app(db_path=Path(tmp_dir) / "visual.db")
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
            res = capture_viewport_screenshots(
                f"http://127.0.0.1:{port}",
                Path(args.out),
                cleanup=not args.keep,
            )
            for name, info in res.items():
                print(f"{name}: {info['width']}x{info['height']} blank={info['is_blank']} -> {info['path']}")
        finally:
            server.shutdown()
            thread.join(timeout=5)


if __name__ == "__main__":
    main()

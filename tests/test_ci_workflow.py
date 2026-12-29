"""Contract tests for GitHub Actions CI workflow and Python requirements."""

from pathlib import Path

import yaml

ROOT_DIR = Path(__file__).resolve().parent.parent
REQUIREMENTS_PATH = ROOT_DIR / "requirements.txt"
WORKFLOW_PATH = ROOT_DIR / ".github" / "workflows" / "ci.yml"


class TestCIWorkflowContract:
    def test_requirements_txt_lists_runtime_and_test_dependencies(self):
        assert REQUIREMENTS_PATH.exists(), "requirements.txt must exist for CI"
        lines = [
            line.strip().lower()
            for line in REQUIREMENTS_PATH.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        joined = "\n".join(lines)
        for pkg in ("flask", "httpx", "pillow", "pytest", "pytest-cov", "pyyaml"):
            assert pkg in joined, f"Missing dependency '{pkg}' in requirements.txt"
        # httpx pulls modern anyio whose pytest plugin requires _pytest.scope (pytest >= 7)
        assert "pytest==6." not in joined, "pytest 6.x lacks _pytest.scope required by anyio's pytest plugin"
        assert "pytest>=8" in joined, "Pin pytest>=8 for clean CI compatibility with anyio and pytest-cov"
        assert "pytest-cov>=5" in joined or "pytest-cov>=6" in joined

    def test_ci_workflow_defines_backend_frontend_and_visual_jobs(self):
        assert WORKFLOW_PATH.exists(), ".github/workflows/ci.yml must exist"
        wf = yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))
        assert isinstance(wf, dict)

        triggers = wf.get("on", wf.get(True))
        assert isinstance(triggers, dict)
        assert triggers["push"]["branches"] == ["main"]
        assert triggers["pull_request"]["branches"] == ["main"]

        jobs = wf["jobs"]
        assert set(jobs.keys()) == {"backend", "frontend", "visual"}

        backend_runs = " ".join(str(s.get("run", "")) for s in jobs["backend"]["steps"])
        assert "pip install -r requirements.txt" in backend_runs
        assert "--cov=tutor" in backend_runs
        assert "--cov-fail-under=100" in backend_runs

        frontend_runs = " ".join(str(s.get("run", "")) for s in jobs["frontend"]["steps"])
        assert "npm ci" in frontend_runs
        assert "npm run test:frontend:cov" in frontend_runs

        visual_steps = jobs["visual"]["steps"]
        visual_uses = " ".join(str(s.get("uses", "")) for s in visual_steps)
        visual_runs = " ".join(str(s.get("run", "")) for s in visual_steps)
        assert "setup-firefox" in visual_uses
        assert "tests/test_visual_inspection.py" in visual_runs

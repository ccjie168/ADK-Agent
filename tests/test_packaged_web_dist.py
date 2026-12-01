"""SLICE-347: the Vue console ships inside the wheel and the image."""

from __future__ import annotations

import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_pyproject_ships_the_web_dist():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")

    assert '"web/dist" = "adk_agent/web_dist"' in text


def test_dockerfile_copies_the_web_dist():
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert "COPY web/dist ./web/dist" in text


def test_resolver_prefers_the_packaged_dist(tmp_path):
    from adk_agent.console import _web_dist_path

    package = tmp_path / "adk_agent"
    packaged = package / "web_dist"
    (packaged / "assets").mkdir(parents=True)
    (packaged / "index.html").write_text("packaged", encoding="utf-8")

    assert _web_dist_path(package, tmp_path / "repo") == packaged


def test_resolver_falls_back_to_the_repo(tmp_path):
    from adk_agent.console import _web_dist_path

    package = tmp_path / "adk_agent"
    package.mkdir()
    repo = tmp_path / "repo"
    repo_dist = repo / "web" / "dist"
    (repo_dist / "assets").mkdir(parents=True)

    assert _web_dist_path(package, repo) == repo_dist


def test_built_wheel_contains_the_vue_shell(tmp_path):
    pytest.importorskip("hatchling", reason="dev.lock provides the build backend")
    wheel_dir = tmp_path / "wheel"
    wheel_dir.mkdir()

    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "wheel",
            "--no-deps",
            "--no-build-isolation",
            "--wheel-dir",
            str(wheel_dir),
            str(ROOT),
        ],
        check=True,
        capture_output=True,
    )

    [wheel] = wheel_dir.glob("adk_agent-*.whl")
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()

    assert "adk_agent/web_dist/index.html" in names
    assert any(name.startswith("adk_agent/web_dist/assets/") for name in names)


def test_browser_smoke_uses_the_installed_package():
    job = (
        (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8").split("browser-smoke", 1)[1]
    )

    assert "PYTHONPATH=src" not in job
    assert "python -m adk_agent demo" in job

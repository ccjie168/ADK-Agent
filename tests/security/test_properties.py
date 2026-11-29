"""SLICE-334: property-style checks for path and reference parsers (ADR-0052)."""

from __future__ import annotations

import random
import string
from pathlib import Path

import pytest

from adk_agent.core import parse_credential_ref
from adk_agent.registry import UnsafePath, safe_join

ROOT = Path(__file__).resolve().parents[2]
_SAFE = string.ascii_letters + string.digits + "-_"
_RANDOM = random.Random(20261130)


def _safe_segment() -> str:
    first = _RANDOM.choice(string.ascii_letters + string.digits)
    rest = "".join(_RANDOM.choice(_SAFE) for _ in range(_RANDOM.randint(0, 23)))
    return first + rest


def test_safe_join_keeps_every_safe_segment_under_the_root(tmp_path):
    root = tmp_path / "root"
    root.mkdir()

    for _ in range(100):
        parts = [_safe_segment() for _ in range(_RANDOM.randint(1, 4))]
        joined = safe_join(root, *parts)

        assert root.resolve() in joined.resolve().parents


@pytest.mark.parametrize("bad", ["..", ".", "a/b", "a\\b", "", "a\x00b"])
def test_safe_join_rejects_traversal_shapes(tmp_path, bad):
    root = tmp_path / "root"
    root.mkdir()

    with pytest.raises((UnsafePath, ValueError)):
        safe_join(root, bad)


def test_credential_reference_round_trips_safe_segments():
    for _ in range(100):
        tenant, name = _safe_segment(), _safe_segment()
        reference = f"secret://{tenant}/{name}"

        assert parse_credential_ref(reference) == (tenant, name)


@pytest.mark.parametrize(
    "reference",
    [
        "secret://one",
        "secret://one/two/three",
        "plain/token",
        "secret://one/two\n",
        "",
    ],
)
def test_credential_reference_rejects_malformed_values(reference):
    with pytest.raises(ValueError):
        parse_credential_ref(reference)


def test_read_only_root_filesystem_is_declared():
    for name in ("deployment.yaml", "multi-replica.yaml"):
        text = (ROOT / "deploy" / "k8s" / name).read_text(encoding="utf-8")
        containers = text.count("imagePullPolicy: IfNotPresent")
        assert text.count("readOnlyRootFilesystem: true") == containers


def test_trivy_scans_manifests():
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    assert "trivy config --severity HIGH,CRITICAL --exit-code 1 deploy/k8s" in workflow
    assert "trivy config --severity HIGH,CRITICAL --exit-code 1 Dockerfile" in workflow


def test_dependabot_covers_pip_npm_actions_docker():
    config = (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")

    for ecosystem in ("pip", "npm", "github-actions", "docker"):
        assert f"package-ecosystem: {ecosystem}" in config

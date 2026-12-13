"""SLICE-396: the Vue console receives the legacy ``/api/live`` auto-refresh."""

from __future__ import annotations

from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_WEB = _ROOT / "web"


def _read(*parts: str) -> str:
    return _WEB.joinpath(*parts).read_text(encoding="utf-8")


def _view(name: str) -> str:
    return _read("src", "views", name)


def test_live_refresh_streams_from_live_endpoint():
    src = _read("src", "composables", "useLiveRefresh.ts")

    assert "export function useLiveRefresh" in src
    assert '"/api/live"' in src
    assert "getReader()" in src
    assert "text/event-stream" in src
    assert "tick" in src


def test_live_refresh_reconnects_with_backoff():
    src = _read("src", "composables", "useLiveRefresh.ts")

    assert "setTimeout" in src
    assert "3000" in src
    assert "30000" in src
    assert "Math.min" in src


def test_live_refresh_closes_on_unmount():
    src = _read("src", "composables", "useLiveRefresh.ts")

    assert "onUnmounted" in src
    assert ".abort()" in src
    assert "clearTimeout" in src
    assert "stopped" in src


def test_live_refresh_degrades_when_streaming_is_unavailable():
    src = _read("src", "composables", "useLiveRefresh.ts")

    assert "typeof AbortController" in src
    assert "typeof fetch" in src or "typeof window.fetch" in src
    assert "return" in src


def test_live_refresh_wired_into_the_five_views():
    expected = {
        "OverviewView.vue": "ops.read",
        "QuotaView.vue": "ops.read",
        "RagView.vue": "ops.read",
        "SemanticsView.vue": "ops.read",
        "ModelView.vue": "model.read",
    }

    for name, capability in expected.items():
        src = _view(name)
        assert "useLiveRefresh" in src, name
        assert "composables/useLiveRefresh" in src, name
        assert capability in src, name


def test_built_bundle_includes_live_refresh():
    bundles = sorted((_WEB / "dist" / "assets").glob("index-*.js"))

    assert bundles, "web/dist/assets has no built JavaScript bundle"
    assert any(
        '"/api/live"' in bundle.read_text(encoding="utf-8")
        or "/api/live" in bundle.read_text(encoding="utf-8")
        for bundle in bundles
    )

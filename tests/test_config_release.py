"""SLICE-365: the signed config release record."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from adk_agent.core import (
    AccessPolicy,
    ConfigRelease,
    canonical_digest,
    release_digest,
)


def _payload(**overrides):
    data = {
        "tenant": "local",
        "release_id": "billing",
        "version": "1",
        "agent_ref": {
            "id": "billing-bot",
            "version": "1.0.0",
            "digest": "a" * 64,
            "artifact_digest": "sha256:" + "b" * 64,
        },
        "model": {"default_model": "litellm:deepseek/deepseek-v4-pro"},
        "model_policy_digest": "c" * 64,
        "tools": [
            {
                "tool_id": "crm.read",
                "version": "1",
                "source": "function",
                "risk_level": "L2",
                "data_classes": ["internal"],
                "entry_digest": "d" * 64,
                "config_digest": None,
            }
        ],
        "connectors": [],
        "policy": None,
        "policy_digest": None,
        "key_id": "publisher-1",
    }
    data.update(overrides)
    return data


def _release(**overrides) -> ConfigRelease:
    payload = _payload(**overrides)
    payload["digest"] = canonical_digest(payload)
    payload.update(
        signature="e" * 128,
        key_id="publisher-1",
        created_at=datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc),
        created_by="alice",
    )
    return ConfigRelease.model_validate(payload)


def test_canonical_digest_is_stable_and_hex():
    first = canonical_digest({"b": 1, "a": [2, 3]})
    second = canonical_digest({"a": [2, 3], "b": 1})

    assert first == second
    assert len(first) == 64
    assert first == first.lower()
    assert all(char in "0123456789abcdef" for char in first)


def test_release_digest_ignores_volatile_fields():
    first = _release()
    payload = _payload()
    payload["digest"] = canonical_digest(payload)
    payload.update(
        signature="f" * 128,
        created_at=datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc),
        created_by="bob",
    )
    second = ConfigRelease.model_validate(payload)

    assert release_digest(first) == first.digest
    assert release_digest(second) == first.digest
    assert release_digest(first) == release_digest(second)


def test_release_digest_includes_key_id():
    first = _release()
    payload = _payload(key_id="publisher-2")
    payload["digest"] = canonical_digest(payload)
    payload.update(
        signature="e" * 128,
        created_at=datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc),
        created_by="alice",
    )
    second = ConfigRelease.model_validate(payload)

    assert second.key_id == "publisher-2"
    assert release_digest(second) != first.digest


def test_release_rejects_naive_created_at():
    payload = _payload()
    payload["digest"] = canonical_digest(payload)
    payload.update(
        signature="e" * 128,
        key_id="publisher-1",
        created_at=datetime(2026, 12, 3, 10, 0),
        created_by="alice",
    )

    with pytest.raises(ValidationError):
        ConfigRelease.model_validate(payload)


def test_release_rejects_unknown_field():
    with pytest.raises(ValidationError):
        _release(unknown="x")


def test_release_requires_an_artifact_digest():
    agent_ref = {
        "id": "billing-bot",
        "version": "1.0.0",
        "digest": "a" * 64,
    }

    with pytest.raises(ValidationError):
        _release(agent_ref=agent_ref)


def test_function_tool_pin_uses_entry_digest():
    tool = {
        "tool_id": "crm.read",
        "version": "1",
        "source": "function",
        "risk_level": "L2",
        "data_classes": ["internal"],
        "config_digest": "d" * 64,
    }

    with pytest.raises(ValidationError):
        _release(tools=[tool])


def test_connector_tool_pin_uses_config_digest():
    tool = {
        "tool_id": "crm.read",
        "version": "1",
        "source": "connector",
        "risk_level": "L2",
        "data_classes": ["internal"],
        "entry_digest": "d" * 64,
    }

    with pytest.raises(ValidationError):
        _release(tools=[tool])


def test_tool_pins_must_be_unique():
    tool = {
        "tool_id": "crm.read",
        "version": "1",
        "source": "function",
        "risk_level": "L2",
        "data_classes": ["internal"],
        "entry_digest": "d" * 64,
    }

    with pytest.raises(ValidationError):
        _release(tools=[tool, tool])


def test_connector_pins_must_be_unique():
    pin = {"connector_id": "crm", "config_digest": "d" * 64}

    with pytest.raises(ValidationError):
        _release(connectors=[pin, pin])


def test_policy_digest_must_match_the_snapshot():
    policy = AccessPolicy(version="1", bindings=[])
    snapshot = policy.model_dump(mode="json")

    with pytest.raises(ValidationError):
        _release(policy=snapshot, policy_digest="0" * 64)


def test_policy_and_digest_are_both_present_or_absent():
    policy = AccessPolicy(version="1", bindings=[])
    snapshot = policy.model_dump(mode="json")

    with pytest.raises(ValidationError):
        _release(policy=None, policy_digest=canonical_digest(snapshot))

    with pytest.raises(ValidationError):
        _release(policy=snapshot, policy_digest=None)


def test_release_rejects_unsafe_names():
    for overrides in (
        {"tenant": "../evil"},
        {"release_id": "../evil"},
        {"version": "1/2"},
    ):
        with pytest.raises(ValidationError):
            _release(**overrides)


def test_release_accepts_null_model_and_policy():
    release = _release(model=None, policy=None)

    assert release.model is None
    assert release.policy is None
    assert release.policy_digest is None

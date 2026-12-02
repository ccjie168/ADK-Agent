"""SLICE-355: runtime model alias fallback (FR-010)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from google.adk.agents import LlmAgent
from google.adk.models import BaseLlm
from google.genai import types

from adk_agent.console import _wrap_model
from adk_agent.core import (
    AgentManifest,
    AgentRef,
    Invocation,
    ModelAlias,
    ModelCandidate,
    ModelPolicy,
    Principal,
)
from adk_agent.core.context import reset_invocation, set_invocation
from adk_agent.models import build_model
from adk_agent.models.gateway import ModelDenied
from adk_agent.models.gateway_llm import GatewayLlm


class FakePart:
    def __init__(self, text: str) -> None:
        self.text = text


class FakeContent:
    def __init__(self, text: str) -> None:
        self.parts = [FakePart(text)]


class FakeUsage:
    prompt_token_count = 3
    candidates_token_count = 2


class FakeResponse:
    def __init__(self, text: str = "hello") -> None:
        self.content = FakeContent(text)
        self.usage_metadata = FakeUsage()


class FakeAudit:
    def __init__(self) -> None:
        self.events = []

    async def emit(self, event) -> None:
        self.events.append(event)


def _policy(candidates=None, *, providers=("gemini", "litellm")) -> ModelPolicy:
    return ModelPolicy(
        provider_allowlist=list(providers),
        model_aliases=[
            ModelAlias(
                alias="primary",
                candidates=candidates
                or [
                    ModelCandidate(provider="gemini", model="m1"),
                    ModelCandidate(provider="gemini", model="m2"),
                ],
            )
        ],
    )


def _invocation() -> Invocation:
    return Invocation(
        run_id="r1",
        trace_id="tr1",
        principal=Principal(tenant="t1", subject="alice", kind="human"),
        agent_ref=AgentRef(id="bot", version="1", digest="d" * 64),
        input="hi",
    )


def _request() -> SimpleNamespace:
    return SimpleNamespace(
        contents=[types.Content(role="user", parts=[types.Part(text="hi")])],
        model="m1",
    )


class ErrorDelegate(BaseLlm):
    async def generate_content_async(self, llm_request, stream=False):
        raise RuntimeError("boom")
        yield  # pragma: no cover


class PartialDelegate(BaseLlm):
    async def generate_content_async(self, llm_request, stream=False):
        yield FakeResponse("partial")
        raise RuntimeError("late boom")


def _collect(gateway: GatewayLlm) -> list:
    async def scenario():
        token = set_invocation(_invocation())
        try:
            return [response async for response in gateway.generate_content_async(_request())]
        finally:
            reset_invocation(token)

    return asyncio.run(scenario())


def test_gateway_llm_falls_back_to_the_next_candidate():
    audit = FakeAudit()
    built: list[str] = []

    def factory(provider: str, model: str) -> BaseLlm:
        built.append(model)

        class OkDelegate(BaseLlm):
            async def generate_content_async(self, llm_request, stream=False):
                yield FakeResponse(f"from-{model}")

        return OkDelegate(model=model)

    gateway = GatewayLlm(
        model="m1",
        delegate=ErrorDelegate(model="m1"),
        provider="gemini",
        policy=_policy(),
        audit=audit,
        model_alias="primary",
        candidates=_policy().model_aliases[0].candidates,
        delegate_factory=factory,
    )

    responses = _collect(gateway)

    assert built == ["m2"]
    assert responses[0].content.parts[0].text == "from-m2"
    errors = [event for event in audit.events if event.status == "error"]
    ok = [event for event in audit.events if event.status == "ok"]
    assert [event.target for event in errors] == ["gemini:m1"]
    assert [event.fallback_count for event in errors] == [0]
    assert [event.target for event in ok] == ["gemini:m2"]
    assert ok[0].fallback_count == 1
    assert ok[0].model_alias == "primary"


def test_gateway_llm_does_not_fall_back_after_partial_output():
    built: list[str] = []

    def factory(provider: str, model: str) -> BaseLlm:
        built.append(model)
        raise AssertionError("must not build another candidate after partial output")

    gateway = GatewayLlm(
        model="m1",
        delegate=PartialDelegate(model="m1"),
        provider="gemini",
        policy=_policy(),
        model_alias="primary",
        candidates=_policy().model_aliases[0].candidates,
        delegate_factory=factory,
    )

    with pytest.raises(RuntimeError):
        _collect(gateway)

    assert built == []


def test_gateway_llm_denies_an_alias_with_no_admitted_candidate():
    audit = FakeAudit()
    called: list[str] = []

    def factory(provider: str, model: str) -> BaseLlm:
        called.append(model)
        raise AssertionError("no candidate should be built")

    gateway = GatewayLlm(
        model="m1",
        delegate=ErrorDelegate(model="m1"),
        provider="gemini",
        policy=_policy(providers=("litellm",)),
        audit=audit,
        model_alias="primary",
        candidates=_policy().model_aliases[0].candidates,
        delegate_factory=factory,
    )

    with pytest.raises(ModelDenied):
        _collect(gateway)

    assert called == []
    [event] = audit.events
    assert event.status == "denied"
    assert event.error_code == "alias_not_allowed"


def test_gateway_llm_filters_candidates_by_data_class():
    audit = FakeAudit()
    candidates = [
        ModelCandidate(provider="gemini", model="m1", allowed_data_classes=["public"]),
        ModelCandidate(provider="gemini", model="m2", allowed_data_classes=["internal"]),
    ]
    policy = _policy(candidates)
    built: list[str] = []

    def factory(provider: str, model: str) -> BaseLlm:
        built.append(model)

        class OkDelegate(BaseLlm):
            async def generate_content_async(self, llm_request, stream=False):
                yield FakeResponse(f"from-{model}")

        return OkDelegate(model=model)

    gateway = GatewayLlm(
        model="m1",
        delegate=ErrorDelegate(model="m1"),
        provider="gemini",
        policy=policy,
        audit=audit,
        model_alias="primary",
        candidates=candidates,
        data_classes=("internal",),
        delegate_factory=factory,
    )

    responses = _collect(gateway)

    assert built == ["m2"]
    assert responses[0].content.parts[0].text == "from-m2"


def _manifest(**overrides) -> AgentManifest:
    payload = {
        "id": "probe",
        "version": "1",
        "tenant": "acme",
        "owner": "ops",
        "model_policy": _policy(),
        "model_alias": "primary",
        "data_scopes": ["internal"],
    }
    payload.update(overrides)
    return AgentManifest.model_validate(payload)


def test_gateway_llm_audits_a_candidate_that_cannot_build():
    audit = FakeAudit()

    def factory(provider: str, model: str) -> BaseLlm:
        raise ImportError("provider package missing")

    gateway = GatewayLlm(
        model="m1",
        delegate=ErrorDelegate(model="m1"),
        provider="gemini",
        policy=_policy(),
        audit=audit,
        model_alias="primary",
        candidates=_policy().model_aliases[0].candidates,
        delegate_factory=factory,
    )

    with pytest.raises(RuntimeError):
        _collect(gateway)

    errors = [event for event in audit.events if event.status == "error"]
    assert [(event.target, event.fallback_count) for event in errors] == [
        ("gemini:m1", 0),
        ("gemini:m2", 1),
    ]


def test_single_provider_failure_keeps_the_original_error():
    gateway = GatewayLlm(
        model="m1",
        delegate=ErrorDelegate(model="m1"),
        provider="gemini",
        policy=ModelPolicy(provider_allowlist=["gemini"]),
    )

    with pytest.raises(RuntimeError) as exc:  # not wrapped in ModelUnavailable
        _collect(gateway)

    assert type(exc.value) is RuntimeError


def test_wrap_model_builds_later_candidates_with_a_spec_string(monkeypatch):
    built: list[str] = []

    def fake_build(spec):
        built.append(spec)

        class OkDelegate(BaseLlm):
            async def generate_content_async(self, llm_request, stream=False):
                yield FakeResponse("from-fake")

        return OkDelegate(model="m2")

    monkeypatch.setattr("adk_agent.models.build_model", fake_build)
    agent = LlmAgent(name="probe", model=build_model("gemini:gemini-2.5-pro"), instruction="x")

    _wrap_model(agent, FakeAudit(), _manifest())

    delegate = agent.model._build("gemini", "m2")
    assert built == ["gemini:m2"]
    assert delegate.model == "m2"


def test_wrap_model_defers_the_first_candidate_build(monkeypatch):
    attempted: list[str] = []

    def fake_build(spec):
        attempted.append(spec)
        if spec == "gemini:m1":
            raise ImportError("provider package missing")

        class OkDelegate(BaseLlm):
            async def generate_content_async(self, llm_request, stream=False):
                yield FakeResponse("from-m2")

        return OkDelegate(model="m2")

    monkeypatch.setattr("adk_agent.models.build_model", fake_build)
    agent = LlmAgent(name="probe", model=build_model("gemini:gemini-2.5-pro"), instruction="x")
    audit = FakeAudit()

    _wrap_model(agent, audit, _manifest())  # must not raise when m1 cannot build

    responses = _collect(agent.model)

    assert attempted == ["gemini:m1", "gemini:m2"]
    assert responses[0].content.parts[0].text == "from-m2"
    assert [(event.status, event.fallback_count) for event in audit.events] == [
        ("error", 0),
        ("ok", 1),
    ]
    assert audit.events[0].egress == "none"  # the failed build sent nothing


def test_wrap_model_keeps_alias_mode_when_admission_denies():
    candidates = [ModelCandidate(provider="gemini", model="m1", allowed_data_classes=["public"])]
    manifest = _manifest(model_policy=_policy(candidates), data_scopes=["confidential"])
    agent = LlmAgent(name="probe", model=build_model("gemini:gemini-2.5-pro"), instruction="x")
    audit = FakeAudit()

    _wrap_model(agent, audit, manifest)

    with pytest.raises(ModelDenied):
        _collect(agent.model)
    [event] = audit.events
    assert event.status == "denied"
    assert event.error_code == "alias_not_allowed"


def test_wrap_model_does_not_share_the_manifest_with_sub_agents():
    child = LlmAgent(name="child", model=build_model("gemini:gemini-2.5-pro"), instruction="x")
    root = LlmAgent(
        name="root",
        model=build_model("gemini:gemini-2.5-pro"),
        instruction="x",
        sub_agents=[child],
    )

    _wrap_model(root, FakeAudit(), _manifest())

    assert root.model.model_alias == "primary"
    assert child.model.model_alias is None
    assert child.model.policy.provider_allowlist == ["gemini"]


def test_wrap_model_without_alias_uses_the_manifest_policy():
    manifest = _manifest(model_alias=None)
    agent = LlmAgent(name="probe", model=build_model("gemini:gemini-2.5-pro"), instruction="x")

    _wrap_model(agent, FakeAudit(), manifest)

    assert agent.model.model_alias is None
    assert agent.model.policy is manifest.model_policy
    assert agent.model.policy.provider_allowlist == ["gemini", "litellm"]


def test_wrap_model_uses_the_manifest_alias():
    agent = LlmAgent(name="probe", model=build_model("gemini:gemini-2.5-pro"), instruction="x")

    _wrap_model(agent, FakeAudit(), _manifest())

    assert isinstance(agent.model, GatewayLlm)
    assert agent.model.model_alias == "primary"
    assert [(c.provider, c.model) for c in agent.model.candidates] == [
        ("gemini", "m1"),
        ("gemini", "m2"),
    ]
    assert agent.model.data_classes == ("internal",)
    assert agent.model.policy.provider_allowlist == ["gemini", "litellm"]


def test_wrap_model_without_manifest_keeps_single_provider():
    agent = LlmAgent(name="probe", model=build_model("gemini:gemini-2.5-pro"), instruction="x")

    _wrap_model(agent, FakeAudit())

    assert isinstance(agent.model, GatewayLlm)
    assert agent.model.model_alias is None
    assert agent.model.candidates == ()
    assert agent.model.policy.provider_allowlist == ["gemini"]

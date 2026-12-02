"""ADK model wrapper that enforces policy and audits model calls."""

from __future__ import annotations

import time
from collections.abc import AsyncGenerator
from typing import Any

from ..adapters.adk.models import BaseLlm, LlmRequest, LlmResponse
from ..audit.hashing import hash_json, hash_text
from ..core import DataClass, ModelCandidate, ModelPolicy
from ..core.context import current_invocation
from .gateway import (
    ModelDenied,
    ModelUnavailable,
    check_model,
    check_provider,
    egress_for,
    emit_model_audit,
)

_PROVIDERS = {
    "Gemini": "gemini",
    "AnthropicLlm": "claude",
    "LiteLlm": "litellm",
    "Claude": "vertex",
}


def provider_for_model(model: BaseLlm) -> str:
    return _PROVIDERS.get(type(model).__name__, type(model).__name__.lower())


def _contents_hash(contents: Any) -> str:
    payload = [
        content.model_dump(mode="json", exclude_none=True)
        if hasattr(content, "model_dump")
        else str(content)
        for content in contents or []
    ]
    return hash_json(payload)


def _response_text(response: Any) -> str:
    content = getattr(response, "content", None)
    parts = getattr(content, "parts", None) or []
    return "".join(part.text for part in parts if getattr(part, "text", None))


def _response_tokens(response: Any) -> int | None:
    usage = getattr(response, "usage_metadata", None)
    if usage is None:
        return None
    prompt = int(getattr(usage, "prompt_token_count", 0) or 0)
    completion = int(getattr(usage, "candidates_token_count", 0) or 0)
    return prompt + completion


class GatewayLlm(BaseLlm):
    """Delegate to another model, enforcing policy, aliases and auditing each call."""

    delegate: BaseLlm
    provider: str
    policy: ModelPolicy
    audit: Any | None = None
    model_alias: str | None = None
    candidates: tuple[ModelCandidate, ...] = ()
    data_classes: tuple[DataClass, ...] = ()
    delegate_factory: Any | None = None

    @property
    def capabilities(self):
        return self.delegate.capabilities

    def _attempts(self) -> list[tuple[str, str]]:
        if self.model_alias is not None:
            # Imported here: routing imports ModelDenied from gateway.
            from .routing import resolve_candidates

            # An alias always resolves at call time: a manifest with a typo or an
            # inadmissible data class must deny, never fall back to the concrete model.
            resolved = resolve_candidates(self.policy, self.model_alias, list(self.data_classes))
            return [(candidate.provider, candidate.model) for candidate in resolved]
        return [(self.provider, self.model)]

    def _build(self, provider: str, model: str) -> BaseLlm:
        if self.delegate_factory is not None:
            return self.delegate_factory(provider, model)
        from . import build_model

        return build_model(f"{provider}:{model}")

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        invocation = current_invocation()
        if invocation is None:
            raise ModelDenied("model call outside an invocation context")

        started = time.perf_counter()
        args_hash = _contents_hash(getattr(llm_request, "contents", None))
        try:
            attempts = self._attempts()
        except ModelDenied:
            await emit_model_audit(
                self.audit,
                invocation,
                provider=self.provider,
                model=getattr(llm_request, "model", None) or self.model,
                args_hash=args_hash,
                result_hash=None,
                tokens=None,
                cost_usd=None,
                egress="none",
                status="denied",
                error_code="alias_not_allowed",
                started=started,
                model_alias=self.model_alias,
            )
            raise

        last_error: Exception | None = None
        for index, (provider, model) in enumerate(attempts):
            if provider == self.provider and model == self.model:
                delegate = self.delegate
            else:
                try:
                    delegate = self._build(provider, model)
                except Exception as exc:  # noqa: BLE001  # a candidate that cannot build
                    await emit_model_audit(
                        self.audit,
                        invocation,
                        provider=provider,
                        model=model,
                        args_hash=args_hash,
                        result_hash=None,
                        tokens=None,
                        cost_usd=None,
                        egress="none",  # nothing was sent: the delegate failed to build
                        status="error",
                        error_code=type(exc).__name__,
                        started=started,
                        model_alias=self.model_alias,
                        fallback_count=index,
                    )
                    last_error = exc
                    continue
            model_name = model
            egress = egress_for(provider)

            try:
                check_provider(provider, self.policy)
            except ModelDenied:
                await emit_model_audit(
                    self.audit,
                    invocation,
                    provider=provider,
                    model=model_name,
                    args_hash=args_hash,
                    result_hash=None,
                    tokens=None,
                    cost_usd=None,
                    egress=egress,
                    status="denied",
                    error_code="provider_not_allowed",
                    started=started,
                    model_alias=self.model_alias,
                    fallback_count=index,
                )
                raise

            try:
                check_model(model, self.policy)
            except ModelDenied:
                await emit_model_audit(
                    self.audit,
                    invocation,
                    provider=provider,
                    model=model_name,
                    args_hash=args_hash,
                    result_hash=None,
                    tokens=None,
                    cost_usd=None,
                    egress=egress,
                    status="denied",
                    error_code="model_not_allowed",
                    started=started,
                    model_alias=self.model_alias,
                    fallback_count=index,
                )
                raise

            last: Any = None
            yielded = False
            try:
                async for response in delegate.generate_content_async(llm_request, stream=stream):
                    last = response
                    yielded = True
                    yield response
            except Exception as exc:
                await emit_model_audit(
                    self.audit,
                    invocation,
                    provider=provider,
                    model=model_name,
                    args_hash=args_hash,
                    result_hash=None,
                    tokens=None,
                    cost_usd=None,
                    egress=egress,
                    status="error",
                    error_code=type(exc).__name__,
                    started=started,
                    model_alias=self.model_alias,
                    fallback_count=index,
                )
                if yielded or self.model_alias is None:
                    raise
                last_error = exc
                continue

            text = _response_text(last) if last is not None else ""
            await emit_model_audit(
                self.audit,
                invocation,
                provider=provider,
                model=model_name,
                args_hash=args_hash,
                result_hash=hash_text(text),
                tokens=_response_tokens(last) if last is not None else None,
                cost_usd=None,
                egress=egress,
                status="ok",
                error_code=None,
                started=started,
                model_alias=self.model_alias,
                fallback_count=index,
            )
            return

        raise ModelUnavailable(
            f"every candidate for alias {self.model_alias!r} failed"
        ) from last_error

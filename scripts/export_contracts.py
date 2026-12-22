#!/usr/bin/env python3
"""Write docs/contracts/*.schema.json from the core models."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from adk_agent.config import FrameworkConfig  # noqa: E402
from adk_agent.core import (  # noqa: E402
    AccessPolicy,
    AgentArtifact,
    AgentLifecycle,
    AgentManifest,
    AgentRef,
    ApprovalDecision,
    ApprovalRequest,
    AuditEvent,
    AuditRecord,
    CanaryPolicy,
    ConfigRelease,
    EvalReport,
    EvalSuiteSpec,
    Invocation,
    MarketIndex,
    MarketPackage,
    MarketRevocations,
    ModelGatewayRequest,
    OrchestrationPlan,
    Principal,
    ProgressEvent,
    QuotaConfig,
    RunEvent,
    SupervisorDecision,
    ToolGatewayRequest,
)
from adk_agent.identity.oidc import OidcConfig  # noqa: E402
from adk_agent.semantics import (  # noqa: E402
    CapabilityBinding,
    RouteDecision,
    RoutingConfig,
    RoutingEvalSet,
    RoutingFeedbackSignal,
    RoutingSuggestion,
)

CONTRACTS = ROOT / "docs" / "contracts"

SCHEMAS: dict[str, type[BaseModel]] = {
    "manifest.schema.json": AgentManifest,
    "agent_artifact.schema.json": AgentArtifact,
    "agent_lifecycle.schema.json": AgentLifecycle,
    "agent_ref.schema.json": AgentRef,
    "principal.schema.json": Principal,
    "invocation.schema.json": Invocation,
    "audit_event.schema.json": AuditEvent,
    "audit_record.schema.json": AuditRecord,
    "approval_request.schema.json": ApprovalRequest,
    "approval_decision.schema.json": ApprovalDecision,
    "framework_config.schema.json": FrameworkConfig,
    "orchestration_plan.schema.json": OrchestrationPlan,
    "supervisor_decision.schema.json": SupervisorDecision,
    "access_policy.schema.json": AccessPolicy,
    "eval_suite_spec.schema.json": EvalSuiteSpec,
    "eval_report.schema.json": EvalReport,
    "canary_policy.schema.json": CanaryPolicy,
    "model_gateway_request.schema.json": ModelGatewayRequest,
    "tool_gateway_request.schema.json": ToolGatewayRequest,
    "progress_event.schema.json": ProgressEvent,
    "run_event.schema.json": RunEvent,
    "quota_config.schema.json": QuotaConfig,
    "oidc_config.schema.json": OidcConfig,
    "release.schema.json": ConfigRelease,
    "market.schema.json": MarketPackage,
    "market_index.schema.json": MarketIndex,
    "market_revocations.schema.json": MarketRevocations,
    "capability_binding.schema.json": CapabilityBinding,
    "route_decision.schema.json": RouteDecision,
    "routing_config.schema.json": RoutingConfig,
    "routing_eval_set.schema.json": RoutingEvalSet,
    "routing_feedback_signal.schema.json": RoutingFeedbackSignal,
    "routing_suggestion.schema.json": RoutingSuggestion,
}


def _canonicalize(node: object) -> object:
    """Sort enum arrays so a schema does not depend on Pydantic's value ordering.

    Pydantic emits ``Literal`` members in an environment-dependent order for
    nullable unions, which made the exported file differ between the local
    Python build and CI. Enum order carries no meaning in JSON Schema.
    """
    if isinstance(node, dict):
        result: dict[str, object] = {}
        for key, value in node.items():
            if key == "enum" and isinstance(value, list):
                result[key] = sorted(value)
            else:
                result[key] = _canonicalize(value)
        return result
    if isinstance(node, list):
        return [_canonicalize(item) for item in node]
    return node


def render() -> dict[str, str]:
    return {
        name: json.dumps(_canonicalize(model.model_json_schema()), indent=2, sort_keys=True) + "\n"
        for name, model in SCHEMAS.items()
    }


def write() -> None:
    CONTRACTS.mkdir(parents=True, exist_ok=True)
    for name, text in render().items():
        (CONTRACTS / name).write_text(text, encoding="utf-8")
        print(f"wrote {CONTRACTS / name}")


if __name__ == "__main__":
    write()

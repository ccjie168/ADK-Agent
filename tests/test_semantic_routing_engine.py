"""SLICE-408: strengthened deterministic routing and governance filters (ADR-0065)."""

from __future__ import annotations

from adk_agent.core import AgentRef, DataClass
from adk_agent.semantics import (
    CapabilityBinding,
    Concept,
    ConceptScheme,
    DataDomain,
    RouteDecision,
    Term,
    route_decision,
)

_DIGEST = "sha256:" + "a" * 64


def _ref(agent: str) -> AgentRef:
    return AgentRef(id=agent, version="1.0.0", digest=_DIGEST)


def _concept(
    concept_id: str,
    pref: str,
    *,
    language: str = "zh",
    alt: tuple[str, ...] = (),
    hidden: tuple[str, ...] = (),
    broader: tuple[str, ...] = (),
) -> Concept:
    return Concept(
        concept_id=concept_id,
        pref_labels=[Term(value=pref, language=language)],
        alt_labels=[Term(value=value, language=language) for value in alt],
        hidden_labels=[Term(value=value, language=language) for value in hidden],
        broader=list(broader),
    )


def _binding(
    capability_id: str,
    concept_id: str,
    agent: str,
    *,
    tool_id: str | None = None,
    data_classes: list[DataClass] | None = None,
    required_capability: str | None = None,
) -> CapabilityBinding:
    return CapabilityBinding(
        capability_id=capability_id,
        concept_id=concept_id,
        tool_id=tool_id or f"tool_{capability_id}",
        agent_ref=_ref(agent),
        data_classes=data_classes,
        required_capability=required_capability,
    )


def _assert_single(decision: RouteDecision, agent: str) -> None:
    assert decision.decision == "single"
    assert decision.selected is not None
    assert decision.selected.agent_ref is not None
    assert decision.selected.agent_ref.id == agent


def test_route_decision_prefers_pref_label_over_earlier_alt_concept():
    scheme = ConceptScheme(
        scheme_id="s",
        concepts=[
            _concept("general", "协议", alt=("合同",)),
            _concept("review", "合同审阅"),
        ],
    )
    bindings = [
        _binding("general.handle", "general", "general-agent"),
        _binding("review.handle", "review", "contract-agent"),
    ]

    decision = route_decision("帮我做合同审阅", scheme, bindings)

    _assert_single(decision, "contract-agent")
    assert decision.selected is not None
    assert decision.selected.matched_label == "合同审阅"


def test_route_decision_prefers_specific_child_concept():
    scheme = ConceptScheme(
        scheme_id="s",
        concepts=[
            _concept("onboarding", "入职", hidden=("劳动合同",)),
            _concept("onboarding_contract", "劳动合同", broader=("onboarding",)),
        ],
    )
    bindings = [
        _binding("hr.handle", "onboarding", "hr-agent"),
        _binding("contract.handle", "onboarding_contract", "onboarding-agent"),
    ]

    decision = route_decision("劳动合同怎么签", scheme, bindings)

    _assert_single(decision, "onboarding-agent")
    assert decision.selected is not None
    assert decision.selected.score > 3.0


def test_route_decision_ignores_negated_mentions():
    scheme = ConceptScheme(
        scheme_id="s",
        concepts=[
            _concept("complaint", "投诉"),
            _concept("contract", "合同"),
            _concept("expense", "报销"),
        ],
    )
    bindings = [
        _binding("support.complaint", "complaint", "support-agent"),
        _binding("contract.review", "contract", "contract-agent"),
        _binding("expense.submit", "expense", "expense-agent"),
    ]

    first = route_decision("不用查合同了，帮我报销", scheme, bindings)
    second = route_decision("不是投诉，帮我审合同", scheme, bindings)

    _assert_single(first, "expense-agent")
    assert {c.agent_ref.id for c in first.candidates if c.agent_ref} == {"expense-agent"}
    _assert_single(second, "contract-agent")
    assert {c.agent_ref.id for c in second.candidates if c.agent_ref} == {"contract-agent"}


def test_route_decision_still_honors_compound_bie_negation():
    scheme = ConceptScheme(
        scheme_id="s",
        concepts=[_concept("contract", "合同"), _concept("expense", "报销")],
    )
    bindings = [
        _binding("contract.review", "contract", "contract-agent"),
        _binding("expense.submit", "expense", "expense-agent"),
    ]

    decision = route_decision("别审合同了，帮我报销", scheme, bindings)

    _assert_single(decision, "expense-agent")


def test_route_decision_negation_cues_ignore_common_bie_words():
    scheme = ConceptScheme(scheme_id="s", concepts=[_concept("contract", "合同")])
    bindings = [_binding("contract.review", "contract", "contract-agent")]

    for utterance in (
        "特别审查合同",
        "请分别审核合同",
        "特别查一下合同",
        "帮我识别合同",
        "别人的合同",
    ):
        decision = route_decision(utterance, scheme, bindings)
        _assert_single(decision, "contract-agent")


def test_route_decision_ignores_english_negation():
    scheme = ConceptScheme(
        scheme_id="s",
        concepts=[
            _concept("contract", "contract", language="en"),
            _concept("expense", "expense", language="en"),
        ],
    )
    bindings = [
        _binding("contract.review", "contract", "contract-agent"),
        _binding("expense.submit", "expense", "expense-agent"),
    ]

    decision = route_decision("do not check the contract, I need expense", scheme, bindings)

    _assert_single(decision, "expense-agent")


def test_route_decision_clarifies_on_close_scores():
    scheme = ConceptScheme(
        scheme_id="s",
        concepts=[
            _concept("expense", "报销"),
            _concept("invoice", "发票"),
        ],
    )
    bindings = [
        _binding("expense.submit", "expense", "expense-agent"),
        _binding("invoice.track", "invoice", "invoice-agent"),
    ]

    decision = route_decision("报销这张发票", scheme, bindings)

    assert decision.decision == "clarify"
    assert decision.selected is None
    assert {c.agent_ref.id for c in decision.candidates if c.agent_ref} == {
        "expense-agent",
        "invoice-agent",
    }


def test_route_decision_single_when_score_gap_is_clear():
    scheme = ConceptScheme(
        scheme_id="s",
        concepts=[
            _concept("expense", "报销"),
            _concept("invoice", "票据", alt=("发票",)),
        ],
    )
    bindings = [
        _binding("expense.submit", "expense", "expense-agent"),
        _binding("invoice.track", "invoice", "invoice-agent"),
    ]

    decision = route_decision("报销这张发票", scheme, bindings)

    _assert_single(decision, "expense-agent")


def test_route_decision_none_when_no_labels_match():
    scheme = ConceptScheme(scheme_id="s", concepts=[_concept("order", "订单")])
    bindings = [_binding("order.lookup", "order", "order-agent")]

    decision = route_decision("今天天气怎么样", scheme, bindings)

    assert decision.decision == "none"
    assert decision.candidates == []
    assert decision.selected is None


def test_route_decision_filters_by_required_capability_before_selection():
    scheme = ConceptScheme(
        scheme_id="s",
        concepts=[_concept("contract", "合同"), _concept("expense", "报销")],
    )
    bindings = [
        _binding("contract.review", "contract", "contract-agent", required_capability="ops.read"),
        _binding("expense.submit", "expense", "expense-agent"),
    ]

    restricted = route_decision("帮我审合同再报销", scheme, bindings, capabilities=["chat.run"])
    unrestricted = route_decision("帮我审合同再报销", scheme, bindings)

    _assert_single(restricted, "expense-agent")
    assert restricted.candidates
    assert all(
        c.agent_ref is not None and c.agent_ref.id == "expense-agent" for c in restricted.candidates
    )
    assert unrestricted.decision == "clarify"


def test_route_decision_filters_by_data_classes_before_selection():
    scheme = ConceptScheme(
        scheme_id="s",
        concepts=[_concept("contract", "合同"), _concept("expense", "报销")],
    )
    bindings = [
        _binding(
            "contract.review",
            "contract",
            "contract-agent",
            data_classes=["confidential"],
        ),
        _binding("expense.submit", "expense", "expense-agent", data_classes=["internal"]),
    ]

    public_only = route_decision(
        "帮我审合同再报销",
        scheme,
        bindings,
        capabilities=["ops.read"],
        data_classes=["public", "internal"],
    )
    confidential = route_decision(
        "帮我审合同再报销",
        scheme,
        bindings,
        capabilities=["ops.read"],
        data_classes=["confidential"],
    )

    _assert_single(public_only, "expense-agent")
    _assert_single(confidential, "contract-agent")


def test_route_decision_falls_back_when_governance_filters_all_candidates():
    scheme = ConceptScheme(scheme_id="s", concepts=[_concept("contract", "合同")])
    bindings = [
        _binding("contract.review", "contract", "contract-agent", required_capability="ops.read")
    ]

    filtered = route_decision("帮我审合同", scheme, bindings, capabilities=["chat.run"])
    allowed = route_decision("帮我审合同", scheme, bindings)

    assert filtered.decision == "fallback"
    assert filtered.candidates == []
    assert filtered.selected is None
    _assert_single(allowed, "contract-agent")


def test_route_decision_consumes_data_domain_sensitivity_when_binding_has_no_data_classes():
    scheme = ConceptScheme(scheme_id="s", concepts=[_concept("claim", "报销")])
    bindings = [_binding("claim.submit", "claim", "expense-agent")]
    domains = [DataDomain(concept_id="claim", sensitivity="restricted")]

    denied = route_decision("帮我报销", scheme, bindings, data_classes=["public"], domains=domains)
    allowed = route_decision(
        "帮我报销", scheme, bindings, data_classes=["restricted"], domains=domains
    )
    explicit = route_decision(
        "帮我报销",
        scheme,
        [
            _binding(
                "claim.submit",
                "claim",
                "expense-agent",
                data_classes=["internal"],
            )
        ],
        data_classes=["internal"],
        domains=domains,
    )

    assert denied.decision == "fallback"
    _assert_single(allowed, "expense-agent")
    _assert_single(explicit, "expense-agent")


def test_route_decision_normalizes_case_and_fullwidth():
    scheme = ConceptScheme(
        scheme_id="s",
        concepts=[_concept("order", "Order", language="en")],
    )
    bindings = [_binding("order.lookup", "order", "order-agent")]

    decision = route_decision("请处理 ＯＲＤＥＲ", scheme, bindings)

    _assert_single(decision, "order-agent")
    assert decision.selected is not None
    assert decision.selected.matched_label == "Order"


def test_route_decision_skips_binding_without_agent_ref():
    scheme = ConceptScheme(scheme_id="s", concepts=[_concept("order", "订单")])
    legacy = CapabilityBinding(
        capability_id="order.legacy",
        concept_id="order",
        tool_id="legacy_order",
    )

    only_legacy = route_decision("帮我查订单", scheme, [legacy])
    with_agent = route_decision(
        "帮我查订单",
        scheme,
        [legacy, _binding("order.lookup", "order", "order-agent")],
    )

    assert only_legacy.decision == "fallback"
    _assert_single(with_agent, "order-agent")
    assert [c.capability_id for c in with_agent.candidates] == ["order.lookup"]


def test_route_decision_rejects_empty_data_classes_allowlist():
    scheme = ConceptScheme(scheme_id="s", concepts=[_concept("claim", "报销")])
    bindings = [_binding("claim.submit", "claim", "expense-agent", data_classes=[])]
    domains = [DataDomain(concept_id="claim", sensitivity="restricted")]

    restricted = route_decision(
        "帮我报销", scheme, bindings, data_classes=["public"], domains=domains
    )
    unrestricted = route_decision("帮我报销", scheme, bindings, domains=domains)

    assert restricted.decision == "fallback"
    assert restricted.candidates == []
    assert unrestricted.decision == "fallback"
    assert unrestricted.candidates == []

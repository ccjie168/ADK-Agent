"""SLICE-346: the reusable scenario templates ship and stay valid."""

from __future__ import annotations

from pathlib import Path

import pytest

from adk_agent.scenarios import load_template, load_templates

TEMPLATES = Path(__file__).resolve().parents[1] / "templates" / "scenarios"

EXPECTED = {
    "contract-review": "合同审阅",
    "employee-onboarding": "员工入职办理",
    "expense-approval": "费用报销审核",
    "procurement-quote": "采购询价与定标",
    "support-ticket": "客服工单处理",
}


def test_every_template_loads_with_a_unique_id():
    templates = load_templates(TEMPLATES)

    assert {template.id: template.title for template in templates} == EXPECTED


@pytest.mark.parametrize("template_id", sorted(EXPECTED))
def test_template_is_ready_for_the_console(template_id):
    template = load_template(TEMPLATES, template_id)

    assert template.audience
    assert template.description
    assert template.agents
    assert template.plan.steps
    assert any(step.approval for step in template.plan.steps)
    assert template.examples
    assert template.requires.min_platform_version
    assert "compose.signing" in template.requires.capabilities


@pytest.mark.parametrize("template_id", sorted(EXPECTED))
def test_template_connectors_reference_secrets_only(template_id):
    template = load_template(TEMPLATES, template_id)

    for connector in template.connectors:
        assert connector.base_url.startswith("https://")
        assert connector.auth_ref is not None
        assert connector.auth_ref.startswith("secret://local/")


@pytest.mark.parametrize("template_id", sorted(EXPECTED))
def test_template_does_not_carry_secret_values(template_id):
    path = TEMPLATES / f"{template_id}.json"
    text = path.read_text(encoding="utf-8")

    assert "Bearer " not in text
    assert "sk-" not in text
    assert "password" not in text.lower()

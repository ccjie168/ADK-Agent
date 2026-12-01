"""SLICE-346: the shipped connector examples import into real tools."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from adk_agent.tools import import_openapi

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "connectors"

CASES = {
    "github-issues": (
        "github",
        {
            "github.listIssues": ("L2", False),
            "github.createIssue": ("L3", True),
            "github.createIssueComment": ("L2", True),
        },
    ),
    "jira-issues": (
        "jira",
        {
            "jira.searchIssues": ("L2", False),
            "jira.createIssue": ("L3", True),
            "jira.transitionIssue": ("L3", True),
        },
    ),
    "slack-messages": (
        "slack",
        {
            "slack.listChannels": ("L2", False),
            "slack.postMessage": ("L3", True),
            "slack.inviteToChannel": ("L2", True),
        },
    ),
}


@pytest.mark.parametrize("stem", sorted(CASES))
def test_connector_example_imports(stem):
    connector_id, expected = CASES[stem]
    document = json.loads((EXAMPLES / f"{stem}.json").read_text(encoding="utf-8"))

    imported = import_openapi(document, connector_id)

    assert imported.skipped == []
    assert {tool.tool_id: (tool.risk_level, tool.write) for tool in imported.tools} == expected
    assert imported.connector.base_url.startswith("https://")


@pytest.mark.parametrize("stem", sorted(CASES))
def test_connector_examples_carry_no_secrets(stem):
    text = (EXAMPLES / f"{stem}.json").read_text(encoding="utf-8")

    assert "secret://" not in text
    assert "Bearer " not in text
    assert "ghp_" not in text
    assert "xoxb-" not in text

"""SLICE-381: the tool gateway executes declarative CLI packages (ADR-0060)."""

from __future__ import annotations

import asyncio
import os
import stat
import sys
from pathlib import Path
from typing import Any

import pytest

from adk_agent.audit import ListAuditSink
from adk_agent.core import (
    AgentRef,
    Invocation,
    PolicyDecision,
    Principal,
    ToolRequest,
)
from adk_agent.tools import FunctionRegistry, FunctionToolGateway
from adk_agent.tools.cli_tools import CliToolError, InstalledCliTool, load_cli_tools

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the fake executable is a POSIX script")

SCRIPT = """#!{python}
import json, os, sys, time
mode = sys.argv[1] if len(sys.argv) > 1 else ""
if mode == "--version":
    sys.exit(int(os.environ.get("FAKE_VERSION_EXIT", "0")))
if mode == "ok":
    print(json.dumps({{"mode": "ok"}}))
elif mode == "env":
    print(json.dumps(dict(os.environ), sort_keys=True))
elif mode == "fail":
    sys.exit(3)
elif mode == "slow":
    time.sleep(30)
elif mode == "big":
    print("x" * 100000)
else:
    print("not json")
"""


class AllowAll:
    async def decide(self, invocation, action, target):
        return PolicyDecision(decision="allow", reason="allowed", policy_version="v1")


def _script(tmp_path: Path) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "fakecli"
    path.write_text(SCRIPT.format(python=sys.executable), encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def _spec(command: str, subcommands: list[str], *, output="json", env=None, timeout=5, cap=None):
    return {
        "schema_version": 1,
        "command": command,
        "requires": {"binaries": [{"name": "fakecli"}], "os": ["linux", "darwin"]},
        "subcommands": [
            {"name": name, "args": {}, "flags": [], "read_only": True} for name in subcommands
        ],
        "output": output,
        "timeout_seconds": timeout,
        "max_output_bytes": cap or 65536,
        "env": env or {},
    }


def _installed(package_id: str, spec: dict, *, network=None) -> InstalledCliTool:
    return InstalledCliTool.model_validate(
        {
            "id": package_id,
            "version": "1.0.0",
            "risk_level": "L2",
            "data_classes": ["internal"],
            "network_hosts": network or [],
            "spec": spec,
        }
    )


def _write_tool(root: Path, package: InstalledCliTool) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / f"{package.id}.json").write_text(package.model_dump_json(), encoding="utf-8")


def _load(root: Path, command: str, enabled: list[str], **kwargs):
    return asyncio.run(
        load_cli_tools(
            root,
            enabled=enabled,
            cli_path=str(root.parent),
            version_check=kwargs.pop("version_check", False),
            **kwargs,
        )
    )


def test_cli_tools_load_only_enabled_packages(tmp_path):
    script = _script(tmp_path)
    root = tmp_path / "tools"
    _write_tool(root, _installed("cli.acme.one", _spec(str(script), ["run"])))
    _write_tool(root, _installed("cli.acme.two", _spec(str(script), ["run"])))

    specs = _load(root, str(script), ["cli.acme.one"])

    assert [spec.tool_id for spec in specs] == ["cli.acme.one.run"]
    with pytest.raises(CliToolError) as raised:
        _load(root, str(script), ["cli.acme.missing"])
    assert raised.value.error_code == "cli_unavailable"


def test_cli_tools_register_one_tool_per_subcommand(tmp_path):
    script = _script(tmp_path)
    root = tmp_path / "tools"
    _write_tool(
        root,
        _installed("cli.acme.one", _spec(str(script), ["run", "check"]), network=["api"]),
    )

    specs = _load(root, str(script), ["cli.acme.one"])

    assert [spec.tool_id for spec in specs] == ["cli.acme.one.run", "cli.acme.one.check"]
    assert all(spec.write is False for spec in specs)
    assert all(spec.egress == "third_party" for spec in specs)


def test_cli_tools_resolve_bare_names_from_cli_path(tmp_path):
    _script(tmp_path)
    root = tmp_path / "tools"
    _write_tool(root, _installed("cli.acme.one", _spec("fakecli", ["run"])))

    assert len(_load(root, "fakecli", ["cli.acme.one"])) == 1
    with pytest.raises(CliToolError) as raised:
        asyncio.run(
            load_cli_tools(root, enabled=["cli.acme.one"], cli_path="", version_check=False)
        )
    assert raised.value.error_code == "cli_unavailable"


def _executor(tmp_path, subcommand, **spec_kwargs):
    script = _script(tmp_path)
    package = _installed("cli.acme.one", _spec(str(script), [subcommand], **spec_kwargs))
    from adk_agent.tools.cli_tools import CliExecutor

    return CliExecutor(package, cli_path=str(tmp_path), version_check=False)


def test_cli_invoke_enforces_the_argument_schema(tmp_path):
    script = _script(tmp_path)
    spec = _spec(str(script), ["run"])
    spec["subcommands"][0]["args"] = {"name": {"type": "string", "pattern": "^[a-z]+$"}}
    package = _installed("cli.acme.one", spec)
    from adk_agent.tools.cli_tools import CliExecutor

    executor = CliExecutor(package, cli_path=str(tmp_path), version_check=False)
    sub = package.spec.subcommands[0]

    with pytest.raises(CliToolError) as missing:
        asyncio.run(executor.invoke(sub, {}))
    with pytest.raises(CliToolError) as unknown:
        asyncio.run(executor.invoke(sub, {"name": "ok", "extra": "x"}))
    with pytest.raises(CliToolError) as pattern:
        asyncio.run(executor.invoke(sub, {"name": "BAD"}))
    for raised in (missing, unknown, pattern):
        assert raised.value.error_code == "cli_not_allowed"


def test_cli_invoke_rejects_unsafe_argv(tmp_path):
    script = _script(tmp_path)
    spec = _spec(str(script), ["run"])
    spec["subcommands"][0]["args"] = {"name": {"type": "string"}}
    package = _installed("cli.acme.one", spec)
    from adk_agent.tools.cli_tools import CliExecutor

    executor = CliExecutor(package, cli_path=str(tmp_path), version_check=False)
    sub = package.spec.subcommands[0]

    for value in ("a\nb", "a\x00b", "x" * 300, "-rf"):
        with pytest.raises(CliToolError) as raised:
            asyncio.run(executor.invoke(sub, {"name": value}))
        assert raised.value.error_code == "cli_not_allowed"


def test_cli_invoke_uses_a_fixed_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("ADK_SECRET_LOCAL_TOK", "s3cr3t")
    monkeypatch.setenv("PARENT_ONLY", "should-not-leak")
    executor = _executor(tmp_path, "env", env={"TOKEN": "secret://local/tok"})

    outcome = asyncio.run(executor.invoke(executor.spec.subcommands[0], {}))

    assert outcome.output["PATH"] == str(tmp_path)
    assert outcome.output["TOKEN"] == "s3cr3t"
    assert "PARENT_ONLY" not in outcome.output


def test_cli_invoke_enforces_timeout_and_output_cap(tmp_path):
    slow = _executor(tmp_path / "slow", "slow", timeout=1)
    with pytest.raises(CliToolError) as timed_out:
        asyncio.run(slow.invoke(slow.spec.subcommands[0], {}))
    assert timed_out.value.error_code == "cli_timeout"

    big = _executor(tmp_path / "big", "big", timeout=10)
    with pytest.raises(CliToolError) as limited:
        asyncio.run(big.invoke(big.spec.subcommands[0], {}))
    assert limited.value.error_code == "cli_output_limit"


def test_cli_invoke_maps_exit_codes_and_json_output(tmp_path):
    failed = _executor(tmp_path / "fail", "fail", output="text")
    with pytest.raises(CliToolError) as raised:
        asyncio.run(failed.invoke(failed.spec.subcommands[0], {}))
    assert raised.value.error_code == "cli_failed"
    assert raised.value.exit_code == 3

    ok = _executor(tmp_path / "ok", "ok", output="json")
    assert asyncio.run(ok.invoke(ok.spec.subcommands[0], {})).output == {"mode": "ok"}

    bad = _executor(tmp_path / "bad", "bad", output="json")
    with pytest.raises(CliToolError) as invalid:
        asyncio.run(bad.invoke(bad.spec.subcommands[0], {}))
    assert invalid.value.error_code == "cli_output_invalid"


def _invocation() -> Invocation:
    return Invocation(
        run_id="r1",
        trace_id="tr1",
        principal=Principal(tenant="local", subject="alice", kind="human"),
        agent_ref=AgentRef(id="bot", version="1", digest="d" * 64),
        input="hi",
    )


def test_cli_invoke_audits_tool_kind_and_exit_code(tmp_path):
    executor = _executor(tmp_path, "ok", output="json")
    sink = ListAuditSink()
    gateway = FunctionToolGateway(FunctionRegistry(_load_specs(executor)), audit=sink)

    response = asyncio.run(
        gateway.invoke(_invocation(), ToolRequest(tool_id="cli.acme.one.ok", args={}), AllowAll())
    )

    assert response.output == {"mode": "ok"}
    [event] = sink.recent()
    assert event.action == "tool.call"
    assert event.tool_kind == "cli"
    assert event.exit_code == 0
    assert event.truncated is False


def _load_specs(executor):
    return [_spec_for(executor, subcommand) for subcommand in executor.spec.subcommands]


def _spec_for(executor, subcommand):
    from adk_agent.tools import ToolSpec

    async def call(**kwargs: Any):
        return await executor.invoke(subcommand, kwargs)

    return ToolSpec(
        tool_id=f"{executor.installed.id}.{subcommand.name}",
        handler=call,
        data_classes=tuple(executor.installed.data_classes),
        risk_level=executor.installed.risk_level,
    )


def test_cli_enable_runs_the_version_check(tmp_path, monkeypatch):
    script = _script(tmp_path)
    root = tmp_path / "tools"
    _write_tool(root, _installed("cli.acme.one", _spec(str(script), ["run"])))
    sink = ListAuditSink()

    _load(root, str(script), ["cli.acme.one"], version_check=True, audit=sink)
    [event] = sink.recent()
    assert event.action == "cli.version_check"
    assert event.status == "ok"

    failing = tmp_path / "badcli"
    failing.write_text(f"#!{sys.executable}\nimport sys\nsys.exit(7)\n", encoding="utf-8")
    failing.chmod(failing.stat().st_mode | stat.S_IXUSR)
    bad_root = tmp_path / "bad-tools"
    _write_tool(bad_root, _installed("cli.acme.bad", _spec(str(failing), ["run"])))
    with pytest.raises(CliToolError) as raised:
        _load(
            bad_root,
            str(failing),
            ["cli.acme.bad"],
            version_check=True,
            audit=ListAuditSink(),
        )
    assert raised.value.error_code == "cli_unavailable"


def test_cli_tools_reject_unsafe_package_ids(tmp_path):
    root = tmp_path / "tools"
    root.mkdir()
    for package_id in (
        "cli.acme",
        "cli..one",
        "cli.acme.one/../../escape",
        "cli.acme.one\\escape",
        "C:\\cli.acme.one",
        "/cli.acme.one",
        "./cli.acme.one",
        "cli.acme.One",
        "cli.acme.one\n",
    ):
        with pytest.raises(CliToolError) as raised:
            _load(root, "", [package_id])
        assert raised.value.error_code == "cli_unavailable"
        assert "invalid cli package id" in str(raised.value)


def test_cli_tools_reject_an_escaped_tool_file(tmp_path):
    script = _script(tmp_path)
    root = tmp_path / "tools"
    root.mkdir()
    package = _installed("cli.acme.one", _spec(str(script), ["run"]))
    outside = tmp_path / "outside.json"
    outside.write_text(package.model_dump_json(), encoding="utf-8")
    (root / "cli.acme.one.json").symlink_to(outside)

    with pytest.raises(CliToolError) as raised:
        _load(root, str(script), ["cli.acme.one"])

    assert raised.value.error_code == "cli_unavailable"
    assert "tools directory" in str(raised.value)

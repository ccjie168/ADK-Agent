"""A read-only demo plugin: one tool that reports the platform's clock.

Register it by exposing ``demo_plugin`` in the ``adk_agent.plugins`` entry point
group (see ``docs/contracts/plugins.md``).  The declared risk is L2; the loader
raises plugin tools to L3, so callers must pass an approval.
"""

from __future__ import annotations

from datetime import datetime, timezone

from adk_agent.core.plugins import PLUGINS_API


async def platform_clock() -> dict:
    return {"now": datetime.now(timezone.utc).isoformat()}


class DemoPlugin:
    name = "demo"
    version = "0.1.0"
    api = PLUGINS_API

    def tools(self):
        return [("demo.platform_clock", platform_clock, "Report the platform's clock")]

"""An in-process operator kill switch (SLICE-352)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any


class RunBlocked(Exception):
    """A run was refused because the kill switch is active."""

    def __init__(self, reason: str = "operator stop") -> None:
        super().__init__(reason)
        self.reason = reason


class KillSwitch:
    """Blocks new runs and cancels the runs registered with it."""

    def __init__(self) -> None:
        self._active = False
        self._reason = ""
        self._tasks: set[asyncio.Task[Any]] = set()
        self._cancelled: set[asyncio.Task[Any]] = set()

    @property
    def active(self) -> bool:
        return self._active

    @property
    def reason(self) -> str:
        return self._reason

    @property
    def in_flight(self) -> int:
        return len(self._tasks)

    def check(self) -> None:
        if self._active:
            raise RunBlocked(self._reason or "operator stop")

    def trip(self, reason: str = "operator stop") -> int:
        self._active = True
        self._reason = reason or "operator stop"
        cancelled = 0
        for task in list(self._tasks):
            if not task.done():
                task.cancel()
                self._cancelled.add(task)
                task.add_done_callback(self._cancelled.discard)
                cancelled += 1
        return cancelled

    def cancelled_by_switch(self, task: asyncio.Task[Any] | None) -> bool:
        """True when ``task`` was cancelled by :meth:`trip`, even after a reset."""
        return task is not None and task in self._cancelled

    def reset(self) -> None:
        self._active = False
        self._reason = ""

    @asynccontextmanager
    async def track(self) -> AsyncIterator[None]:
        task = asyncio.current_task()
        if task is not None:
            self._tasks.add(task)
        try:
            yield
        finally:
            if task is not None:
                self._tasks.discard(task)


__all__ = ["KillSwitch", "RunBlocked"]

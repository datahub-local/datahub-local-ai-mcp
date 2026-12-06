"""A per-call deadline, so an abandoned call stops instead of holding a worker.

The bridge has its own timeout and abandoning a request does not stop the work
behind it: before this, an abandoned `find_object` kept a tool worker for its full
run, and a retry queued behind it (measured 64.9s on 2026-11-14). The deadline is
shorter than the bridge's and is enforced at every blocking operation, so the
worker returns near the deadline rather than when the slowest backend answers.
"""

from __future__ import annotations

import contextvars
import time

from . import config


class DeadlineExceeded(RuntimeError):
    """The call ran past its server-side deadline."""


_state: contextvars.ContextVar[tuple[float, float] | None] = contextvars.ContextVar(
    "mcp_tool_deadline", default=None
)


def start(seconds: float | None, started: float | None = None) -> None:
    """Begin a deadline of ``seconds``; zero or less disables it.

    ``started`` is when the request arrived. Passing it makes queue wait count
    against the deadline, so a call that waited for a worker does not then get a
    fresh budget and outlive the bridge.
    """
    budget = config.tool_deadline() if seconds is None else seconds
    if budget <= 0:
        _state.set(None)
        return
    begin = time.monotonic() if started is None else started
    _state.set((begin + budget, budget))


def clear() -> None:
    _state.set(None)


def remaining() -> float | None:
    state = _state.get()
    if state is None:
        return None
    return state[0] - time.monotonic()


def expired() -> bool:
    left = remaining()
    return left is not None and left <= 0


def check() -> None:
    if expired():
        raise DeadlineExceeded(message())


def timeout(configured: float | None = None) -> float | None:
    """The timeout one blocking request should use.

    The deadline's remainder when one is set, never more than the backend's own
    timeout. ``None`` means the caller had no timeout of its own and none is
    imposed.
    """
    left = remaining()
    if left is None:
        return configured
    if left <= 0:
        raise DeadlineExceeded(message())
    return left if configured is None else min(configured, left)


def message() -> str:
    state = _state.get()
    budget = state[1] if state else config.tool_deadline()
    return (
        f"did not finish within its {budget:g}s server-side deadline "
        f"(MCP_TOOL_DEADLINE_SECONDS); the call was stopped. Retry, or ask a "
        f"narrower question."
    )

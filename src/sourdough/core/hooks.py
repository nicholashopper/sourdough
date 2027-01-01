"""In-process post-commit hook bus so features react without importing each other."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from typing import Any

from sourdough.core.actor import Actor
from sourdough.core.db import register_after_commit

HookHandler = Callable[[Actor, dict[str, Any]], None]

_HANDLERS: dict[str, list[HookHandler]] = defaultdict(list)


def on(event: str, handler: HookHandler) -> None:
    """Subscribe `handler` to run after commit whenever `event` is emitted."""
    if handler not in _HANDLERS[event]:
        _HANDLERS[event].append(handler)


def emit_after_commit(event: str, actor: Actor, payload: dict[str, Any]) -> None:
    """Schedule all subscribers for `event` to run after the current transaction commits."""
    handlers = list(_HANDLERS.get(event, ()))
    if not handlers:
        return
    snapshot = dict(payload)

    def _fire() -> None:
        for fn in handlers:
            fn(actor, snapshot)

    register_after_commit(_fire)


def clear_handlers() -> None:
    _HANDLERS.clear()

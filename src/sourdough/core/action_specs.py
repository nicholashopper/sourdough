"""ActionKindSpec contract, policy verdict dataclass, bound-hash helper, and registry."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from sourdough.core.actor import Actor
from sourdough.core.db import Conn
from sourdough.core.decisions import DecisionInput, DecisionResult, Question
from sourdough.core.errors import bad_request
from sourdough.core.workspaces import AuthorityMode


class UncertainExecutionError(Exception):
    """Raised by an executor when an external side effect may have occurred before failure."""


@dataclass(frozen=True)
class PolicyVerdict:
    outcome: Literal["allow", "escalate", "block"]
    reason: str
    code: str = "ok"


@dataclass(frozen=True)
class ActionKindSpec:
    kind: str
    default_authority: AuthorityMode | None = None
    undo_seconds: int = 10
    required_approvals: int = 1
    canonical_payload: Callable[[dict[str, Any]], dict[str, Any]] = lambda p: dict(p)
    deterministic_policy: Callable[[Conn, Actor, dict[str, Any]], PolicyVerdict] = (
        lambda _conn, _actor, _p: PolicyVerdict("allow", "ok")
    )
    decision_input: Callable[[dict[str, Any]], DecisionInput] = lambda p: DecisionInput(
        text=json.dumps(p, sort_keys=True)
    )
    decision_questions: Sequence[Question] = field(default_factory=tuple)
    decision_router: Callable[[Mapping[str, DecisionResult]], PolicyVerdict] | None = None
    correlation_keys: Callable[[dict[str, Any]], list[str]] = lambda _p: []
    executor: Callable[[Actor, dict[str, Any]], dict[str, Any]] | None = None


_KINDS: dict[str, ActionKindSpec] = {}


def register_action_kind(spec: ActionKindSpec) -> None:
    _KINDS[spec.kind] = spec


def get_action_kind(kind: str) -> ActionKindSpec:
    spec = _KINDS.get(kind)
    if spec is None:
        raise bad_request(f"Unknown action kind: {kind}", code="unknown_action_kind")
    return spec


def list_action_kinds() -> tuple[ActionKindSpec, ...]:
    return tuple(_KINDS.values())


def clear_action_kinds() -> None:
    _KINDS.clear()


def compute_bound_hash(kind: str, canonical_payload: Mapping[str, Any]) -> str:
    raw = json.dumps(
        {"kind": kind, "payload": canonical_payload},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()

"""Deterministic workspace guardrails and System-1 decision routing thresholds.

Layer 2 (`domain/`) remains free of feature-specific SQL queries so individual feature
slices under `features/` can be added or ejected cleanly without touching `domain/`.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sourdough.core.actions import PolicyVerdict
from sourdough.core.decisions import DecisionResult

SENSITIVE_ESCALATE_THRESHOLD = 0.35
MAX_SUMMARY_CHARS = 4000


def validate_outbound_message(payload: Mapping[str, Any]) -> PolicyVerdict:
    """Domain-neutral validation for outbound recipient + summary action payloads."""
    recipient = str(payload.get("recipient") or "").strip()
    summary = str(payload.get("summary") or "").strip()

    if not recipient or len(recipient) > 200 or any(ch.isspace() for ch in recipient):
        return PolicyVerdict(
            "block", "Recipient must be a non-empty identifier without spaces", "invalid_recipient"
        )
    if not summary:
        return PolicyVerdict("block", "Summary cannot be empty", "empty_summary")
    if len(summary) > MAX_SUMMARY_CHARS:
        return PolicyVerdict(
            "block", f"Summary exceeds {MAX_SUMMARY_CHARS} characters", "summary_too_long"
        )
    if payload.get("require_review"):
        return PolicyVerdict("escalate", "Caller requested human review", "caller_requested_review")
    return PolicyVerdict("allow", "ok")


def route_dispatch_decision(results: Mapping[str, DecisionResult]) -> PolicyVerdict:
    """Route System-1 referee probabilities to allow or escalate."""
    sensitive = results.get("contains_sensitive_info")
    if (
        sensitive
        and sensitive.available
        and (sensitive.prob or 0.0) >= SENSITIVE_ESCALATE_THRESHOLD
    ):
        return PolicyVerdict(
            "escalate",
            f"Flagged as potentially sensitive (p={sensitive.prob:.2f} >= {SENSITIVE_ESCALATE_THRESHOLD:.2f})",
            "sensitive_content",
        )
    return PolicyVerdict("allow", "Referee cleared outgoing message")

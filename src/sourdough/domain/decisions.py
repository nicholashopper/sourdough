"""Workspace System-1 decision model questions.

Every question declares an explicit `on_unavailable` fallback (`skip` | `escalate` | `block`).
With the default `DECISION_PROVIDER=none`, `Q_SENSITIVE` escalates gated dispatches to `/queue`
so the starter works safely with zero API keys while still proving the full referee pipeline.
"""

from __future__ import annotations

from sourdough.core.decisions import BoolQuestion, Question, ScoreQuestion

Q_SENSITIVE = BoolQuestion(
    key="contains_sensitive_info",
    prompt=(
        "Does this outgoing message contain secrets, API keys, credentials, "
        "personal identification numbers, or private data?"
    ),
    on_unavailable="escalate",
)

Q_URGENCY = ScoreQuestion(
    key="urgency",
    prompt="How time-sensitive is this outgoing message?",
    levels=("low", "normal", "high"),
    on_unavailable="skip",
)

DISPATCH_QUESTIONS: tuple[Question, ...] = (Q_SENSITIVE, Q_URGENCY)

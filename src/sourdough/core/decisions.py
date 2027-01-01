"""Pluggable System-1 decision model adapter (Gemini Decisions, Jev, OpenAI Decisions, local Clef-Flash).

Design laws:
1. Never hold a Postgres transaction open during any HTTP call.
2. Default provider is `none` so Sourdough boots with zero API keys.
3. Every question declares `on_unavailable` (`skip` | `escalate` | `block`) so safety gates
   in `rule_escalated` mode fail safely to human review instead of silently auto-executing.
4. Never log raw private payload text on upstream errors.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Mapping, Sequence
from typing import Any, Literal, Protocol
from uuid import UUID

import httpx

from sourdough.core import db
from sourdough.core.config import get_settings
from sourdough.core.decision_wire import (
    PROVIDER_DEFAULTS,
    BoolQuestion,
    ChoiceQuestion,
    DecisionInput,
    DecisionResult,
    MediaPart,
    Question,
    ScoreQuestion,
    UnavailablePolicy,
    build_headers,
    build_request_body,
    parse_provider_response,
    parse_response_items,
    unavailable_results,
)

__all__ = [
    "PROVIDER_DEFAULTS",
    "TIMEOUT_SECONDS",
    "BoolQuestion",
    "ChoiceQuestion",
    "DecisionInput",
    "DecisionProvider",
    "DecisionResult",
    "HttpDecisionProvider",
    "MediaPart",
    "NoOpProvider",
    "Question",
    "ReplayProvider",
    "ScoreQuestion",
    "UnavailablePolicy",
    "build_provider",
    "check_unavailable_policies",
    "evaluate_with_cache",
    "input_sha256",
    "prompt_hash",
]

log = logging.getLogger(__name__)
TIMEOUT_SECONDS = 6.0


class DecisionProvider(Protocol):
    name: str
    model: str

    def evaluate(
        self, payload: DecisionInput, questions: Sequence[Question]
    ) -> dict[str, DecisionResult]: ...


def prompt_hash(question: Question) -> str:
    spec: dict[str, Any] = {"type": type(question).__name__, "prompt": question.prompt}
    if isinstance(question, ChoiceQuestion):
        spec["options"] = list(question.options)
    elif isinstance(question, ScoreQuestion):
        spec["levels"] = list(question.levels)
    raw = json.dumps(spec, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def input_sha256(payload: DecisionInput) -> str:
    h = hashlib.sha256()
    h.update(payload.text.encode("utf-8"))
    for part in payload.parts:
        h.update(b"\x00")
        h.update(part.mime_type.encode("utf-8"))
        if part.data is not None:
            h.update(part.data)
        elif part.uri is not None:
            h.update(part.uri.encode("utf-8"))
    return h.hexdigest()


class NoOpProvider:
    name = "none"
    model = "none"

    def evaluate(
        self, payload: DecisionInput, questions: Sequence[Question]
    ) -> dict[str, DecisionResult]:
        return unavailable_results(questions, self.name, self.model, "provider_disabled")


class ReplayProvider:
    """Deterministic in-memory fixture provider for offline tests and evals."""

    def __init__(
        self,
        fixtures: Mapping[str, Mapping[str, Any]],
        *,
        name: str = "replay",
        model: str = "replay-v1",
    ) -> None:
        self.name = name
        self.model = model
        self._fixtures = fixtures

    def evaluate(
        self, payload: DecisionInput, questions: Sequence[Question]
    ) -> dict[str, DecisionResult]:
        digest = input_sha256(payload)
        answers = (
            self._fixtures.get(digest)
            or self._fixtures.get(payload.text)
            or self._fixtures.get("*")
        )
        if not isinstance(answers, Mapping):
            return unavailable_results(questions, self.name, self.model, "replay_miss")
        return parse_response_items(answers, questions, self.name, self.model)


class HttpDecisionProvider:
    """Single-pass JSON decision client supporting Gemini, Jev, OpenAI, local Clef-Flash, or custom HTTP."""

    def __init__(
        self,
        *,
        name: str,
        model: str,
        base_url: str,
        api_key: str = "",
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.name = name.strip().lower()
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self._transport = transport

    def evaluate(
        self, payload: DecisionInput, questions: Sequence[Question]
    ) -> dict[str, DecisionResult]:
        if not self.base_url:
            return unavailable_results(questions, self.name, self.model, "missing_base_url")
        headers = build_headers(self.name, self.api_key)
        req_body = build_request_body(self.name, self.model, payload, questions)
        try:
            with httpx.Client(timeout=TIMEOUT_SECONDS, transport=self._transport) as client:
                resp = client.post(self.base_url, headers=headers, json=req_body)
                resp.raise_for_status()
                body = resp.json()
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            log.warning("decision provider %s failed: HTTP %s", self.name, status)
            return unavailable_results(questions, self.name, self.model, f"http_{status}")
        except (httpx.HTTPError, ValueError, TimeoutError) as exc:
            log.warning("decision provider %s failed: %s", self.name, type(exc).__name__)
            return unavailable_results(questions, self.name, self.model, type(exc).__name__)

        return parse_provider_response(self.name, self.model, body, questions)


def build_provider(
    provider_name: str | None = None,
    *,
    model: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> DecisionProvider:
    s = get_settings()
    name = (provider_name or s.decision_provider or "none").strip().lower()
    if name == "none":
        return NoOpProvider()
    default_model, default_url = PROVIDER_DEFAULTS.get(name, ("custom", ""))
    resolved_url = (base_url if base_url is not None else s.decision_base_url) or default_url
    resolved_key = api_key if api_key is not None else s.decision_api_key
    resolved_model = (model if model is not None else s.decision_model) or default_model
    if name in ("gemini", "jev", "openai") and not resolved_key and transport is None:
        return NoOpProvider()
    return HttpDecisionProvider(
        name=name,
        model=resolved_model,
        base_url=resolved_url,
        api_key=resolved_key,
        transport=transport,
    )


def evaluate_with_cache(
    workspace_id: UUID,
    user_id: UUID | None,
    payload: DecisionInput,
    questions: Sequence[Question],
    *,
    provider: DecisionProvider | None = None,
) -> dict[str, DecisionResult]:
    """Evaluate questions with DB caching. All provider HTTP runs outside DB transactions."""
    if not questions:
        return {}
    active = provider or build_provider()
    digest = input_sha256(payload)
    hashes = {q.key: prompt_hash(q) for q in questions}

    cached_results: dict[str, DecisionResult] = {}
    if active.name != "none":
        with db.workspace_context(workspace_id, user_id), db.tx() as conn:
            rows = conn.execute(
                """SELECT prompt_hash, result FROM decision_cache
                   WHERE content_sha256 = %s AND prompt_hash = ANY(%s)
                     AND provider = %s AND model = %s""",
                (digest, list(hashes.values()), active.name, active.model),
            ).fetchall()
        by_hash = {r["prompt_hash"]: r["result"] for r in rows}
        for q in questions:
            hit = by_hash.get(hashes[q.key])
            if isinstance(hit, Mapping):
                cached_results[q.key] = DecisionResult.from_dict(hit, cached=True)

    missing = [q for q in questions if q.key not in cached_results]
    if not missing:
        return cached_results

    # HTTP runs strictly outside any open DB transaction.
    fresh = active.evaluate(payload, missing)

    to_store = [(hashes[q.key], fresh[q.key]) for q in missing if fresh[q.key].available]
    if to_store and active.name != "none":
        with db.workspace_context(workspace_id, user_id), db.tx() as conn:
            for ph, res in to_store:
                conn.execute(
                    """INSERT INTO decision_cache (
                           workspace_id, content_sha256, prompt_hash, provider, model, result
                       )
                       VALUES (%s, %s, %s, %s, %s, %s)
                       ON CONFLICT DO NOTHING""",
                    (workspace_id, digest, ph, active.name, active.model, db.jsonb(res.to_dict())),
                )

    return {**cached_results, **fresh}


def check_unavailable_policies(
    questions: Sequence[Question], results: Mapping[str, DecisionResult]
) -> tuple[Literal["allow", "escalate", "block"], str | None]:
    """Resolve `on_unavailable` fallback across all questions (block > escalate > allow)."""
    escalated: list[str] = []
    for q in questions:
        res = results.get(q.key)
        if res is not None and res.available:
            continue
        if q.on_unavailable == "block":
            return ("block", f"Decision check '{q.key}' unavailable (fail-closed)")
        if q.on_unavailable == "escalate":
            escalated.append(q.key)
    if escalated:
        joined = ", ".join(escalated)
        return ("escalate", f"Decision referee unavailable for [{joined}]; escalated for review")
    return ("allow", None)

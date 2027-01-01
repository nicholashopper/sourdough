"""Provider-specific wire formatters and response parsers for System-1 decision APIs.

Supported wire contracts:
- `gemini`: Gemini Decisions API (`POST /v1beta/decisions`, `x-goog-api-key`, `noul`/`choice`/`score` map).
- `jev`: TypeSafe System One API (`POST /v1/systemone`, `Authorization: Bearer`, `state` + `questions` map).
- `openai`: OpenAI Decisions API (`POST /v1/decisions`, `Authorization: Bearer`, `predicate`/`choice`/`score` list).
- `local_clef` & `custom_http`: Generic JSON contract (`input` parts + `questions` list -> `results` map).
"""

from __future__ import annotations

import base64
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

UnavailablePolicy = Literal["skip", "escalate", "block"]

PROVIDER_DEFAULTS: dict[str, tuple[str, str]] = {
    "gemini": (
        "gemini-decision-2",
        "https://generativelanguage.googleapis.com/v1beta/decisions",
    ),
    "jev": (
        "jev-latest",
        "https://api.typesafe.ai/v1/systemone",
    ),
    "openai": (
        "gpt-6-luna",
        "https://api.openai.com/v1/decisions",
    ),
    "local_clef": (
        "clef-flash-9b",
        "http://127.0.0.1:8081/v1/decisions",
    ),
    "custom_http": ("custom", ""),
}


@dataclass(frozen=True)
class MediaPart:
    mime_type: str
    data: bytes | None = None
    uri: str | None = None


@dataclass(frozen=True)
class DecisionInput:
    text: str = ""
    parts: tuple[MediaPart, ...] = ()


@dataclass(frozen=True)
class BoolQuestion:
    key: str
    prompt: str
    on_unavailable: UnavailablePolicy = "skip"


@dataclass(frozen=True)
class ChoiceQuestion:
    key: str
    prompt: str
    options: tuple[str, ...]
    on_unavailable: UnavailablePolicy = "skip"


@dataclass(frozen=True)
class ScoreQuestion:
    key: str
    prompt: str
    levels: tuple[str, ...]
    on_unavailable: UnavailablePolicy = "skip"


Question = BoolQuestion | ChoiceQuestion | ScoreQuestion


@dataclass(frozen=True)
class DecisionResult:
    key: str
    available: bool
    prob: float | None = None
    top: str | None = None
    expected: float | None = None
    probs: dict[str, float] = field(default_factory=dict)
    confidence: float = 0.0
    provider: str = "none"
    model: str = "none"
    cached: bool = False
    error_code: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "available": self.available,
            "prob": self.prob,
            "top": self.top,
            "expected": self.expected,
            "probs": self.probs,
            "confidence": self.confidence,
            "provider": self.provider,
            "model": self.model,
            "cached": self.cached,
            "error_code": self.error_code,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], *, cached: bool = False) -> DecisionResult:
        return cls(
            key=str(data["key"]),
            available=bool(data.get("available", False)),
            prob=float(data["prob"]) if data.get("prob") is not None else None,
            top=str(data["top"]) if data.get("top") is not None else None,
            expected=float(data["expected"]) if data.get("expected") is not None else None,
            probs={str(k): float(v) for k, v in (data.get("probs") or {}).items()},
            confidence=float(data.get("confidence", 0.0)),
            provider=str(data.get("provider", "none")),
            model=str(data.get("model", "none")),
            cached=cached,
            error_code=str(data["error_code"]) if data.get("error_code") else None,
        )


def unavailable_results(
    questions: Sequence[Question], provider: str, model: str, error_code: str
) -> dict[str, DecisionResult]:
    return {
        q.key: DecisionResult(
            key=q.key,
            available=False,
            provider=provider,
            model=model,
            error_code=error_code,
        )
        for q in questions
    }


def build_headers(provider: str, api_key: str) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if not api_key:
        return headers
    if provider == "gemini":
        headers["x-goog-api-key"] = api_key
    else:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def _generic_parts(payload: DecisionInput) -> list[dict[str, Any]]:
    parts: list[dict[str, Any]] = []
    if payload.text:
        parts.append({"type": "text", "text": payload.text})
    for part in payload.parts:
        if part.data is not None:
            parts.append(
                {
                    "type": "inline_data",
                    "mime_type": part.mime_type,
                    "data_b64": base64.b64encode(part.data).decode("ascii"),
                }
            )
        elif part.uri is not None:
            parts.append({"type": "file_uri", "mime_type": part.mime_type, "uri": part.uri})
    return parts


def _gemini_input(payload: DecisionInput) -> str | list[dict[str, Any]]:
    if not payload.parts:
        return payload.text
    parts: list[dict[str, Any]] = []
    if payload.text:
        parts.append({"text": payload.text})
    for part in payload.parts:
        if part.data is not None:
            parts.append(
                {
                    "inline_data": {
                        "mime_type": part.mime_type,
                        "data": base64.b64encode(part.data).decode("ascii"),
                    }
                }
            )
        elif part.uri is not None:
            parts.append(
                {
                    "file_data": {
                        "mime_type": part.mime_type,
                        "file_uri": part.uri,
                    }
                }
            )
    return parts


def _openai_input(payload: DecisionInput) -> str | list[dict[str, Any]]:
    if not payload.parts:
        return payload.text
    parts: list[dict[str, Any]] = []
    if payload.text:
        parts.append({"type": "input_text", "text": payload.text})
    for part in payload.parts:
        if part.data is not None:
            parts.append(
                {
                    "type": "input_file",
                    "mime_type": part.mime_type,
                    "data": base64.b64encode(part.data).decode("ascii"),
                }
            )
        elif part.uri is not None:
            parts.append(
                {
                    "type": "input_file",
                    "mime_type": part.mime_type,
                    "file_url": part.uri,
                }
            )
    return parts


def _noul_question_wire(q: Question) -> dict[str, Any]:
    """Wire format shared by Gemini Decisions and TypeSafe Jev (`noul`/`choice`/`score`)."""
    if isinstance(q, BoolQuestion):
        return {"type": "noul", "instructions": q.prompt}
    if isinstance(q, ChoiceQuestion):
        return {
            "type": "choice",
            "instructions": q.prompt,
            "criteria": {opt: opt for opt in q.options},
        }
    return {
        "type": "score",
        "instructions": q.prompt,
        "criteria": list(q.levels),
    }


def _openai_question_wire(q: Question) -> dict[str, Any]:
    if isinstance(q, BoolQuestion):
        return {"type": "predicate", "name": q.key, "instructions": q.prompt}
    if isinstance(q, ChoiceQuestion):
        return {
            "type": "choice",
            "name": q.key,
            "instructions": q.prompt,
            "choices": [{"value": opt, "description": opt} for opt in q.options],
        }
    return {
        "type": "score",
        "name": q.key,
        "instructions": q.prompt,
        "levels": [{"label": lvl, "description": lvl} for lvl in q.levels],
    }


def _generic_question_wire(q: Question) -> dict[str, Any]:
    if isinstance(q, BoolQuestion):
        return {"id": q.key, "type": "bool", "prompt": q.prompt}
    if isinstance(q, ChoiceQuestion):
        return {"id": q.key, "type": "choice", "prompt": q.prompt, "options": list(q.options)}
    return {"id": q.key, "type": "score", "prompt": q.prompt, "levels": list(q.levels)}


def build_request_body(
    provider: str, model: str, payload: DecisionInput, questions: Sequence[Question]
) -> dict[str, Any]:
    if provider == "gemini":
        return {
            "model": model,
            "input": _gemini_input(payload),
            "questions": {q.key: _noul_question_wire(q) for q in questions},
        }
    if provider == "jev":
        state: str | list[dict[str, Any]] = payload.text if not payload.parts else _generic_parts(payload)
        return {
            "model": model,
            "state": state,
            "questions": {q.key: _noul_question_wire(q) for q in questions},
        }
    if provider == "openai":
        return {
            "model": model,
            "input": _openai_input(payload),
            "questions": [_openai_question_wire(q) for q in questions],
        }
    return {
        "model": model,
        "input": _generic_parts(payload),
        "questions": [_generic_question_wire(q) for q in questions],
    }


def _first_present(entry: Mapping[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        val = entry.get(key)
        if val is not None:
            return val
    return None


def _parse_probs(raw_probs: Any, q: Question) -> dict[str, float]:
    if isinstance(raw_probs, Mapping):
        return {str(k): float(v) for k, v in raw_probs.items()}
    if isinstance(raw_probs, list):
        if isinstance(q, ScoreQuestion) and len(raw_probs) == len(q.levels):
            return {lvl: float(v) for lvl, v in zip(q.levels, raw_probs, strict=True)}
        if isinstance(q, ChoiceQuestion) and len(raw_probs) == len(q.options):
            return {opt: float(v) for opt, v in zip(q.options, raw_probs, strict=True)}
    return {}


def parse_response_items(
    raw_items: Mapping[str, Any], questions: Sequence[Question], provider: str, model: str
) -> dict[str, DecisionResult]:
    out: dict[str, DecisionResult] = {}
    for q in questions:
        entry = raw_items.get(q.key)
        if not isinstance(entry, Mapping):
            out[q.key] = DecisionResult(
                key=q.key,
                available=False,
                provider=provider,
                model=model,
                error_code="missing_answer",
            )
            continue
        try:
            raw_probs = _first_present(entry, ("probs", "probabilities", "rubric_breakdown"))
            probs = _parse_probs(raw_probs, q)
            raw_prob = _first_present(entry, ("prob", "noul", "probability"))
            prob = float(raw_prob) if raw_prob is not None else None
            if isinstance(q, BoolQuestion) and prob is None and "true" in probs:
                prob = probs["true"]
            raw_top = _first_present(entry, ("top", "choice", "selected"))
            top = str(raw_top) if raw_top is not None else None
            if isinstance(q, ChoiceQuestion) and top is None and probs:
                top = max(probs, key=probs.__getitem__)
            raw_exp = _first_present(entry, ("expected", "score", "value"))
            expected = float(raw_exp) if raw_exp is not None else None
            raw_conf = _first_present(entry, ("confidence",))
            confidence = float(raw_conf) if raw_conf is not None else 1.0
        except (TypeError, ValueError):
            out[q.key] = DecisionResult(
                key=q.key,
                available=False,
                provider=provider,
                model=model,
                error_code="invalid_answer",
            )
            continue
        out[q.key] = DecisionResult(
            key=q.key,
            available=True,
            prob=prob,
            top=top,
            expected=expected,
            probs=probs,
            confidence=confidence,
            provider=provider,
            model=model,
        )
    return out


def _extract_raw_map(provider: str, body: Any) -> Mapping[str, Any] | None:
    if not isinstance(body, Mapping):
        return None
    container_keys: tuple[str, ...]
    if provider == "gemini":
        container_keys = ("answers", "decisions", "results")
    elif provider == "jev":
        container_keys = ("answers", "results")
    elif provider == "openai":
        container_keys = ("answers", "decisions", "results")
    else:
        container_keys = ("results", "answers", "decisions")

    for key in container_keys:
        container = body.get(key)
        if isinstance(container, Mapping):
            return container
        if isinstance(container, list):
            mapped: dict[str, Any] = {}
            for item in container:
                if not isinstance(item, Mapping):
                    continue
                item_key = _first_present(item, ("name", "id", "key"))
                if item_key is not None and str(item_key):
                    mapped[str(item_key)] = item
            return mapped
    return None


def parse_provider_response(
    provider: str, model: str, body: Any, questions: Sequence[Question]
) -> dict[str, DecisionResult]:
    raw_items = _extract_raw_map(provider, body)
    if raw_items is None:
        return unavailable_results(questions, provider, model, "invalid_response")
    return parse_response_items(raw_items, questions, provider, model)

"""Structured domain-neutral API errors shared by HTTP, MCP, and CLI surfaces."""

from __future__ import annotations

from typing import Any


class ApiError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        body: dict[str, Any] = {"error": {"code": self.code, "message": self.message}}
        if self.details:
            body["error"]["details"] = self.details
        return body


def bad_request(
    message: str, *, code: str = "bad_request", details: dict[str, Any] | None = None
) -> ApiError:
    return ApiError(400, code, message, details=details)


def unauthorized(
    message: str = "Authentication required", *, code: str = "unauthorized"
) -> ApiError:
    return ApiError(401, code, message)


def forbidden(message: str = "Permission denied", *, code: str = "forbidden") -> ApiError:
    return ApiError(403, code, message)


def human_only(message: str = "Only a signed-in human member can perform this action") -> ApiError:
    return ApiError(403, "human_only", message)


def not_found(message: str = "Resource not found", *, code: str = "not_found") -> ApiError:
    return ApiError(404, code, message)


def conflict(
    message: str, *, code: str = "conflict", details: dict[str, Any] | None = None
) -> ApiError:
    return ApiError(409, code, message, details=details)


def policy_blocked(
    message: str, *, code: str = "policy_blocked", details: dict[str, Any] | None = None
) -> ApiError:
    return ApiError(422, code, message, details=details)

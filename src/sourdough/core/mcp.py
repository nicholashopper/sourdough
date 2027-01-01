"""Dual-era stateless Streamable HTTP MCP server (`POST /mcp`) + Postgres rate limiter.

Supports both:
- MCP 2026-07-28 (stateless `server/discover`, `_meta["io.modelcontextprotocol/protocolVersion"]`,
  `MCP-Protocol-Version` header, and `-32022` `UnsupportedProtocolVersionError`)
- MCP 2025-11-25 (`initialize` handshake negotiating `protocolVersion` + `202 Accepted` on
  JSON-RPC notifications)
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from sourdough import __version__
from sourdough.core import auth, db, roles
from sourdough.core.actor import Actor
from sourdough.core.config import get_settings
from sourdough.core.errors import ApiError

log = logging.getLogger(__name__)
router = APIRouter(tags=["mcp"], include_in_schema=False)

PROTOCOL_VERSION = "2026-07-28"
LEGACY_PROTOCOL_VERSION = "2025-11-25"
SUPPORTED_PROTOCOL_VERSIONS: tuple[str, ...] = (PROTOCOL_VERSION, LEGACY_PROTOCOL_VERSION)
META_PROTOCOL_VERSION_KEY = "io.modelcontextprotocol/protocolVersion"
UNSUPPORTED_PROTOCOL_VERSION_CODE = -32022
MAX_BODY_BYTES = 1024 * 1024
WINDOW_SECONDS = 60


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[[Actor, dict[str, Any]], dict[str, Any]]
    read_only: bool = False


_TOOLS: dict[str, ToolSpec] = {}


def register_tool(spec: ToolSpec) -> None:
    _TOOLS[spec.name] = spec


def list_tools() -> tuple[ToolSpec, ...]:
    return tuple(_TOOLS.values())


def clear_tools() -> None:
    _TOOLS.clear()


def _rate_limit_check(workspace_id: UUID, token: str) -> tuple[bool, int]:
    cap = get_settings().mcp_rate_limit
    if cap <= 0:
        return (True, 0)
    now = time.time()
    start = math.floor(now / WINDOW_SECONDS) * WINDOW_SECONDS
    window = datetime.fromtimestamp(start, UTC)
    retry = max(1, math.ceil(start + WINDOW_SECONDS - now))
    key = hashlib.sha256(token.encode("utf-8")).hexdigest()[:24]
    try:
        with db.workspace_context(workspace_id), db.tx() as conn:
            row = conn.execute(
                """INSERT INTO rate_bucket (workspace_id, token_key, window_start, hits)
                   VALUES (%s, %s, %s, 1)
                   ON CONFLICT (workspace_id, token_key, window_start)
                   DO UPDATE SET hits = rate_bucket.hits + 1
                   RETURNING hits, (xmax = 0) AS opened""",
                (workspace_id, key, window),
            ).fetchone()
            assert row is not None
            if row["opened"]:
                conn.execute(
                    "DELETE FROM rate_bucket WHERE token_key = %s AND window_start < %s",
                    (key, window),
                )
            return (int(row["hits"]) <= cap, retry)
    except Exception:
        log.warning("MCP rate limit failed open")
        return (True, 0)


def _jsonrpc_ok(
    req_id: Any, result: dict[str, Any], *, protocol_version: str = PROTOCOL_VERSION
) -> JSONResponse:
    return JSONResponse(
        {"jsonrpc": "2.0", "id": req_id, "result": result},
        headers={"MCP-Protocol-Version": protocol_version},
    )


def _jsonrpc_error(
    req_id: Any,
    code: int,
    message: str,
    *,
    status: int = 200,
    data: dict[str, Any] | None = None,
    protocol_version: str = PROTOCOL_VERSION,
) -> JSONResponse:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return JSONResponse(
        {"jsonrpc": "2.0", "id": req_id, "error": err},
        status_code=status,
        headers={"MCP-Protocol-Version": protocol_version},
    )


def _instructions(actor: Actor) -> str:
    role_line = (
        f"Active role: {actor.agent_role_slug}."
        if actor.agent_role_slug
        else "Workspace runs in roleless mode; all workspace tools are enabled."
    )
    return (
        f"Connected to Sourdough workspace as agent '{actor.name}'. {role_line} "
        "Routine domain mutations audit immediately; gated actions follow the workspace "
        "authority dial (auto, rule_escalated, approve, or quorum). Agents never self-approve."
    )


def _resolve_protocol_version(
    req_id: Any, params: dict[str, Any], header_version: str | None
) -> tuple[str | None, JSONResponse | None]:
    meta = params.get("_meta")
    if meta is not None and not isinstance(meta, dict):
        return (None, _jsonrpc_error(req_id, -32602, "_meta must be an object"))
    meta_ver = meta.get(META_PROTOCOL_VERSION_KEY) if isinstance(meta, dict) else None
    header_ver = header_version.strip() if header_version and header_version.strip() else None

    if meta_ver is not None and (
        not isinstance(meta_ver, str) or meta_ver not in SUPPORTED_PROTOCOL_VERSIONS
    ):
        return (
            None,
            _jsonrpc_error(
                req_id,
                UNSUPPORTED_PROTOCOL_VERSION_CODE,
                "UnsupportedProtocolVersionError",
                data={"requested": meta_ver, "supported": list(SUPPORTED_PROTOCOL_VERSIONS)},
            ),
        )
    if header_ver is not None and header_ver not in SUPPORTED_PROTOCOL_VERSIONS:
        return (
            None,
            _jsonrpc_error(
                req_id,
                UNSUPPORTED_PROTOCOL_VERSION_CODE,
                "UnsupportedProtocolVersionError",
                data={"requested": header_ver, "supported": list(SUPPORTED_PROTOCOL_VERSIONS)},
            ),
        )
    if meta_ver is not None and header_ver is not None and meta_ver != header_ver:
        return (
            None,
            _jsonrpc_error(
                req_id,
                UNSUPPORTED_PROTOCOL_VERSION_CODE,
                "UnsupportedProtocolVersionError: conflicting protocol versions",
                data={
                    "requested": meta_ver,
                    "header": header_ver,
                    "supported": list(SUPPORTED_PROTOCOL_VERSIONS),
                },
            ),
        )
    return (meta_ver or header_ver or PROTOCOL_VERSION, None)


def dispatch_rpc(
    actor: Actor,
    payload: dict[str, Any],
    *,
    protocol_version: str | None = None,
    request_id: str | None = None,
) -> Response:
    """Execute one JSON-RPC 2.0 MCP message (usable directly in unit tests and HTTP)."""
    has_id = "id" in payload
    req_id = payload.get("id")
    method = str(payload.get("method") or "")
    params = payload.get("params") if payload.get("params") is not None else {}
    if not isinstance(params, dict):
        return _jsonrpc_error(req_id, -32602, "params must be an object")

    negotiated, ver_err = _resolve_protocol_version(req_id, params, protocol_version)
    if ver_err is not None:
        return ver_err
    assert negotiated is not None

    if not has_id:
        return Response(status_code=202, headers={"MCP-Protocol-Version": negotiated})

    if method == "server/discover":
        return _jsonrpc_ok(
            req_id,
            {
                "protocolVersion": negotiated,
                "supportedProtocolVersions": list(SUPPORTED_PROTOCOL_VERSIONS),
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "sourdough", "version": __version__},
                "instructions": _instructions(actor),
            },
            protocol_version=negotiated,
        )

    if method == "initialize":
        client_ver = params.get("protocolVersion")
        if isinstance(client_ver, str) and client_ver in SUPPORTED_PROTOCOL_VERSIONS:
            agreed = client_ver
        elif isinstance(client_ver, str) and client_ver:
            agreed = LEGACY_PROTOCOL_VERSION
        else:
            agreed = negotiated
        return _jsonrpc_ok(
            req_id,
            {
                "protocolVersion": agreed,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "sourdough", "version": __version__},
                "instructions": _instructions(actor),
            },
            protocol_version=agreed,
        )

    if method in ("notifications/initialized", "ping"):
        return _jsonrpc_ok(req_id, {}, protocol_version=negotiated)

    if method == "tools/list":
        visible = [
            {
                "name": t.name,
                "description": t.description,
                "inputSchema": t.input_schema,
                "annotations": {"readOnlyHint": t.read_only},
            }
            for t in _TOOLS.values()
            if roles.tool_allowed(actor.agent_role_slug, t.name)
        ]
        return _jsonrpc_ok(req_id, {"tools": visible}, protocol_version=negotiated)

    if method == "tools/call":
        name = str(params.get("name") or "")
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            return _jsonrpc_error(
                req_id, -32602, "arguments must be an object", protocol_version=negotiated
            )
        spec = _TOOLS.get(name)
        if spec is None or not roles.tool_allowed(actor.agent_role_slug, name):
            return _jsonrpc_error(
                req_id, -32601, f"Unknown or disallowed tool: {name}", protocol_version=negotiated
            )
        err_req_id = request_id or actor.request_id or uuid4().hex[:16]
        call_actor = actor if actor.request_id else replace(actor, request_id=err_req_id)
        try:
            data = spec.handler(call_actor, args)
        except ApiError as exc:
            return _jsonrpc_ok(
                req_id,
                {
                    "isError": True,
                    "content": [{"type": "text", "text": json.dumps(exc.to_dict())}],
                },
                protocol_version=negotiated,
            )
        except Exception:
            log.exception("MCP tool '%s' failed [request_id=%s]", name, err_req_id)
            return _jsonrpc_ok(
                req_id,
                {
                    "isError": True,
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(
                                {
                                    "error": {
                                        "code": "internal_error",
                                        "message": "Internal server error",
                                        "request_id": err_req_id,
                                    }
                                }
                            ),
                        }
                    ],
                },
                protocol_version=negotiated,
            )
        safe_text = db.dumps(data)
        return _jsonrpc_ok(
            req_id,
            {
                "isError": False,
                "structuredContent": json.loads(safe_text),
                "content": [{"type": "text", "text": safe_text}],
            },
            protocol_version=negotiated,
        )

    return _jsonrpc_error(
        req_id, -32601, f"Unsupported method: {method}", protocol_version=negotiated
    )


@router.api_route("/mcp", methods=["GET", "DELETE"])
def mcp_method_not_allowed() -> Response:
    return JSONResponse(
        {"error": "method_not_allowed", "message": "Stateless MCP endpoint accepts POST only"},
        status_code=405,
        headers={"Allow": "POST"},
    )


@router.post("/mcp")
async def mcp_endpoint(request: Request) -> Response:
    auth_header = request.headers.get("authorization", "")
    token = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else ""
    actor = auth.authenticate_bearer(token)
    if actor is None:
        meta_url = f"{get_settings().public_url}/.well-known/oauth-protected-resource/mcp"
        return JSONResponse(
            {"error": "unauthorized"},
            status_code=401,
            headers={"WWW-Authenticate": f'Bearer resource_metadata="{meta_url}"'},
        )

    allowed, retry = _rate_limit_check(actor.workspace_id, token)
    if not allowed:
        return JSONResponse(
            {"error": "rate_limited"},
            status_code=429,
            headers={"Retry-After": str(retry)},
        )

    raw_body = await request.body()
    if len(raw_body) > MAX_BODY_BYTES:
        return _jsonrpc_error(None, -32600, "Request body exceeds 1 MB cap", status=413)
    try:
        body = json.loads(raw_body)
    except ValueError:
        return _jsonrpc_error(None, -32700, "Parse error", status=400)
    if not isinstance(body, dict):
        return _jsonrpc_error(None, -32600, "JSON-RPC payload must be an object", status=400)
    req_id = request.headers.get("x-request-id") or uuid4().hex[:16]
    return dispatch_rpc(
        replace(actor, request_id=req_id),
        body,
        protocol_version=request.headers.get("mcp-protocol-version"),
        request_id=req_id,
    )

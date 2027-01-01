"""OAuth 2.1 (RFC 9728/8414, DCR, PKCE S256, rotating refresh), CIMD SSRF guards, and dual-era MCP."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from sourdough.core import actions, auth, cimd, config, mcp, roles
from sourdough.core.actor import Actor
from sourdough.core.errors import ApiError

pytestmark = pytest.mark.usefixtures("clean_db")


class _InputFinder(HTMLParser):
    def __init__(self, target_name: str) -> None:
        super().__init__()
        self._target = target_name
        self.value: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "input" or self.value is not None:
            return
        mapping = dict(attrs)
        if mapping.get("name") == self._target and mapping.get("value") is not None:
            self.value = mapping["value"]


def _hidden(html_text: str, name: str) -> str:
    parser = _InputFinder(name)
    parser.feed(html_text)
    assert parser.value is not None, f"Hidden input {name!r} not found in HTML"
    return parser.value


def _login(client: TestClient, *, slug: str, identity: str, passcode: str) -> None:
    page = client.get("/login")
    assert page.status_code == 200
    csrf_tok = _hidden(page.text, "csrf_token")
    res = client.post(
        "/login",
        data={"slug": slug, "identity": identity, "passcode": passcode, "csrf_token": csrf_tok},
        follow_redirects=False,
    )
    assert res.status_code == 303


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    return verifier, challenge


def test_cimd_ssrf_and_redirect_uri_guards() -> None:
    assert cimd.is_metadata_url("https://client.example.com/oauth.json")
    assert not cimd.is_metadata_url("http://client.example.com/oauth.json")
    with pytest.raises(cimd.CimdError):
        cimd.fetch("https://127.0.0.1/oauth.json")
    with pytest.raises(cimd.CimdError):
        cimd.fetch("https://localhost/oauth.json")

    for bad_ip in ("127.0.0.1", "169.254.169.254", "10.0.0.1", "100.64.0.5", "::1", "fc00::1"):
        assert not cimd.address_ok(bad_ip), f"Expected {bad_ip} blocked"
    assert cimd.address_ok("93.184.216.34")

    assert cimd.redirect_uri_ok("http://127.0.0.1:4312/cb")
    assert cimd.redirect_uri_ok("https://app.example.com/callback")
    assert cimd.redirect_uri_ok("cursor://oauth/callback")
    assert not cimd.redirect_uri_ok("javascript:alert(1)")
    assert not cimd.redirect_uri_ok("http://evil.example.com/cb")
    assert not cimd.redirect_uri_ok("https://app.example.com/cb#frag")


def test_oauth_discovery_dcr_pkce_refresh_rotation_and_reuse_revocation(
    client: TestClient, workspace_owner: tuple[dict, Actor]
) -> None:
    _ws, _alice = workspace_owner

    # 1. RFC 9728 + RFC 8414 discovery
    prm = client.get("/.well-known/oauth-protected-resource/mcp")
    assert prm.status_code == 200
    assert prm.json()["resource"].endswith("/mcp")

    asm = client.get("/.well-known/oauth-authorization-server")
    assert asm.status_code == 200
    assert "S256" in asm.json()["code_challenge_methods_supported"]
    assert asm.json()["client_id_metadata_document_supported"] is True

    # 2. Unauthenticated POST /mcp returns 401 + WWW-Authenticate resource_metadata
    unauth = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert unauth.status_code == 401
    assert "resource_metadata=" in unauth.headers.get("www-authenticate", "")

    # 3. Dynamic Client Registration
    reg = client.post(
        "/oauth/register",
        json={"client_name": "Test Harness", "redirect_uris": ["http://127.0.0.1:8765/cb"]},
    )
    assert reg.status_code == 201
    client_id = reg.json()["client_id"]

    # 4. Human signs in, views styled OAuth consent page, and authorizes PKCE S256 request
    _login(client, slug="alpha", identity="alice@example.test", passcode="pass-alpha")

    verifier, challenge = _pkce_pair()
    auth_get = client.get(
        "/oauth/authorize",
        params={
            "client_id": client_id,
            "redirect_uri": "http://127.0.0.1:8765/cb",
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "xyz123",
        },
    )
    assert auth_get.status_code == 200
    assert "Test Harness" in auth_get.text
    assert "Alpha Workspace" in auth_get.text
    assert "auth-stage" in auth_get.text  # Styled oauth_consent.html template rendered

    ticket = _hidden(auth_get.text, "ticket")
    csrf_tok = _hidden(auth_get.text, "csrf_token")

    # Missing CSRF rejected on /oauth/authorize POST
    bad_csrf = client.post(
        "/oauth/authorize",
        data={"ticket": ticket, "decision": "approve", "agent_name": "my-harness"},
        follow_redirects=False,
    )
    assert bad_csrf.status_code == 403
    assert bad_csrf.json()["error"] == "invalid_csrf"

    consent = client.post(
        "/oauth/authorize",
        data={
            "ticket": ticket,
            "csrf_token": csrf_tok,
            "decision": "approve",
            "agent_name": "my-harness",
        },
        follow_redirects=False,
    )
    assert consent.status_code in (302, 303)
    qs = parse_qs(urlparse(consent.headers["location"]).query)
    assert qs["state"] == ["xyz123"]
    code = qs["code"][0]

    # 5. Missing/wrong client_id or PKCE verifier fails; valid verifier yields access + refresh tokens.
    no_cid = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": "",
            "redirect_uri": "http://127.0.0.1:8765/cb",
            "code_verifier": verifier,
        },
    )
    assert no_cid.status_code == 400
    assert no_cid.json()["error"] == "invalid_grant"

    wrong_cid = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": "sdc_wrong",
            "redirect_uri": "http://127.0.0.1:8765/cb",
            "code_verifier": verifier,
        },
    )
    assert wrong_cid.status_code == 400

    bad_tok = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": client_id,
            "redirect_uri": "http://127.0.0.1:8765/cb",
            "code_verifier": "x" * 50,
        },
    )
    assert bad_tok.status_code == 400

    tok = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": client_id,
            "redirect_uri": "http://127.0.0.1:8765/cb",
            "code_verifier": verifier,
        },
    )
    assert tok.status_code == 200
    access_1 = tok.json()["access_token"]
    refresh_1 = tok.json()["refresh_token"]

    # 6. Access token authenticates POST /mcp initialize + tools/list + tools/call
    hdr = {"Authorization": f"Bearer {access_1}"}
    init = client.post(
        "/mcp", headers=hdr, json={"jsonrpc": "2.0", "id": 1, "method": "initialize"}
    )
    assert init.status_code == 200
    assert init.json()["result"]["serverInfo"]["name"] == "sourdough"

    tools_res = client.post(
        "/mcp", headers=hdr, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
    )
    names = {t["name"] for t in tools_res.json()["result"]["tools"]}
    assert {"kb_search", "kb_create", "action_list", "audit_list", "help"} <= names
    assert "approve_action" not in names

    # 7. Rotating refresh token yields fresh pair; replaying old refresh token revokes the entire grant!
    ref = client.post(
        "/oauth/token",
        data={"grant_type": "refresh_token", "refresh_token": refresh_1, "client_id": client_id},
    )
    assert ref.status_code == 200
    access_2 = ref.json()["access_token"]
    assert access_2 != access_1

    replayed = client.post(
        "/oauth/token",
        data={"grant_type": "refresh_token", "refresh_token": refresh_1, "client_id": client_id},
    )
    assert replayed.status_code == 400
    assert replayed.json()["error"] == "invalid_grant"

    # Access token 2 is now revoked too because grant reuse was detected!
    after_revoke = client.post(
        "/mcp",
        headers={"Authorization": f"Bearer {access_2}"},
        json={"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
    )
    assert after_revoke.status_code == 401


def test_dual_era_mcp_protocol_and_opaque_errors(
    client: TestClient, workspace_owner: tuple[dict, Actor]
) -> None:
    _ws, alice = workspace_owner
    minted = auth.create_agent_and_token(alice, agent_name="dual-era-bot")
    hdr = {"Authorization": f"Bearer {minted['token']}"}

    # 1. GET / DELETE /mcp return 405 with Allow: POST
    for method in ("GET", "DELETE"):
        r = client.request(method, "/mcp", headers=hdr)
        assert r.status_code == 405
        assert r.headers.get("allow") == "POST"

    # 2. 2026-07-28 server/discover + _meta + MCP-Protocol-Version header
    disc = client.post(
        "/mcp",
        headers={**hdr, "MCP-Protocol-Version": "2026-07-28"},
        json={
            "jsonrpc": "2.0",
            "id": 10,
            "method": "server/discover",
            "params": {"_meta": {mcp.META_PROTOCOL_VERSION_KEY: "2026-07-28"}},
        },
    )
    assert disc.status_code == 200
    assert disc.headers.get("mcp-protocol-version") == "2026-07-28"
    disc_res = disc.json()["result"]
    assert disc_res["protocolVersion"] == "2026-07-28"
    assert disc_res["supportedProtocolVersions"] == ["2026-07-28", "2025-11-25"]
    assert disc_res["serverInfo"]["name"] == "sourdough"

    # 3. Unsupported protocol version returns JSON-RPC -32022 with supported list
    bad_meta = client.post(
        "/mcp",
        headers=hdr,
        json={
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/list",
            "params": {"_meta": {mcp.META_PROTOCOL_VERSION_KEY: "1999-01-01"}},
        },
    )
    assert bad_meta.status_code == 200
    assert bad_meta.json()["error"]["code"] == -32022
    assert bad_meta.json()["error"]["data"]["supported"] == ["2026-07-28", "2025-11-25"]

    bad_hdr = client.post(
        "/mcp",
        headers={**hdr, "MCP-Protocol-Version": "2099-99-99"},
        json={"jsonrpc": "2.0", "id": 12, "method": "tools/list"},
    )
    assert bad_hdr.json()["error"]["code"] == -32022

    conflict_ver = client.post(
        "/mcp",
        headers={**hdr, "MCP-Protocol-Version": "2025-11-25"},
        json={
            "jsonrpc": "2.0",
            "id": 13,
            "method": "tools/list",
            "params": {"_meta": {mcp.META_PROTOCOL_VERSION_KEY: "2026-07-28"}},
        },
    )
    assert conflict_ver.json()["error"]["code"] == -32022

    # 4. 2025-11-25 initialize fallback negotiates legacy version
    legacy_init = client.post(
        "/mcp",
        headers=hdr,
        json={
            "jsonrpc": "2.0",
            "id": 14,
            "method": "initialize",
            "params": {"protocolVersion": "2025-11-25"},
        },
    )
    assert legacy_init.status_code == 200
    assert legacy_init.json()["result"]["protocolVersion"] == "2025-11-25"
    assert legacy_init.headers.get("mcp-protocol-version") == "2025-11-25"

    # 5. JSON-RPC notification (no "id") returns HTTP 202 Accepted with empty body
    notif = client.post(
        "/mcp",
        headers={**hdr, "MCP-Protocol-Version": "2025-11-25"},
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
    )
    assert notif.status_code == 202
    assert notif.content == b""

    # 6. Unexpected exception in tools/call returns opaque internal_error with request_id (no leak)
    def _exploding_tool(_actor: Actor, _args: dict) -> dict:
        raise RuntimeError("TOP_SECRET_INTERNAL_TRACE_98765")

    mcp.register_tool(
        mcp.ToolSpec(
            name="test_boom",
            description="Throws an unexpected runtime error",
            input_schema={"type": "object"},
            handler=_exploding_tool,
        )
    )
    boom = client.post(
        "/mcp",
        headers=hdr,
        json={
            "jsonrpc": "2.0",
            "id": 15,
            "method": "tools/call",
            "params": {"name": "test_boom", "arguments": {}},
        },
    )
    assert boom.status_code == 200
    assert "TOP_SECRET_INTERNAL_TRACE_98765" not in boom.text
    result = boom.json()["result"]
    assert result["isError"] is True
    err_payload = json.loads(result["content"][0]["text"])
    assert err_payload["error"]["code"] == "internal_error"
    assert err_payload["error"]["request_id"]


def test_optional_roles_and_wildcard_operator_role(
    client: TestClient, workspace_owner: tuple[dict, Actor]
) -> None:
    _ws, alice = workspace_owner
    roles.register_roles(
        (
            roles.RoleSpec(
                slug="reader",
                label="Reader",
                description="Read-only observer",
                allowed_tools=frozenset({"kb_search", "action_list", "help"}),
                allowed_action_kinds=frozenset(),
            ),
            roles.RoleSpec(
                slug="operator",
                label="Operator",
                description="Full tool and action wildcard role",
                allowed_tools=frozenset({"*"}),
                allowed_action_kinds=frozenset({"*"}),
            ),
        )
    )
    actions.register_action_kind(
        actions.ActionKindSpec(
            kind="test.role_op",
            default_authority="approve",
            executor=lambda _a, _p: {"ok": True},
        )
    )

    assert roles.tool_allowed("operator", "any_future_tool") is True
    assert roles.action_kind_allowed("operator", "any.future.kind") is True
    assert roles.tool_allowed("reader", "kb_create") is False
    assert roles.action_kind_allowed("reader", "test.role_op") is False

    reader_mint = auth.create_agent_and_token(alice, agent_name="readonly-bot", role_slug="reader")
    reader_hdr = {"Authorization": f"Bearer {reader_mint['token']}"}

    listed = client.post(
        "/mcp", headers=reader_hdr, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    )
    names = {t["name"] for t in listed.json()["result"]["tools"]}
    assert names == {"kb_search", "action_list", "help"}

    blocked = client.post(
        "/mcp",
        headers=reader_hdr,
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "kb_create", "arguments": {"title": "Nope", "body": "Blocked"}},
        },
    )
    assert blocked.json()["error"]["code"] == -32601

    reader_actor = auth.authenticate_bearer(reader_mint["token"])
    assert reader_actor is not None
    with pytest.raises(ApiError):
        auth.create_agent_and_token(reader_actor, agent_name="nested")

    # Wildcard operator agent sees all registered tools and can propose actions.
    op_mint = auth.create_agent_and_token(alice, agent_name="op-bot", role_slug="operator")
    op_hdr = {"Authorization": f"Bearer {op_mint['token']}"}
    op_listed = client.post(
        "/mcp", headers=op_hdr, json={"jsonrpc": "2.0", "id": 3, "method": "tools/list"}
    )
    op_names = {t["name"] for t in op_listed.json()["result"]["tools"]}
    assert {"kb_search", "kb_create", "action_list", "audit_list", "help"} <= op_names

    op_actor = auth.authenticate_bearer(op_mint["token"])
    assert op_actor is not None
    queued = actions.propose_action(op_actor, "test.role_op", {"ok": 1})
    assert queued["status"] == "pending"

    # REST /api/actions/{id}/execute?ignore_undo_window=true blocks agent with 403 human_only.
    actions.approve_action(alice, queued["id"], bound_hash=queued["bound_hash"])
    skip_undo = client.post(
        f"/api/actions/{queued['id']}/execute",
        params={"ignore_undo_window": "true"},
        headers=op_hdr,
    )
    assert skip_undo.status_code == 403
    assert skip_undo.json()["error"]["code"] == "human_only"


def test_oauth_refresh_revoke_and_register_rate_limit(
    client: TestClient,
    workspace_owner: tuple[dict, Actor],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _ws, alice = workspace_owner
    reg = client.post(
        "/oauth/register",
        json={"client_name": "Revoke Client", "redirect_uris": ["http://127.0.0.1:9123/cb"]},
    )
    assert reg.status_code == 201
    client_id = reg.json()["client_id"]

    _login(client, slug="alpha", identity="alice@example.test", passcode="pass-alpha")
    verifier, challenge = _pkce_pair()
    auth_get = client.get(
        "/oauth/authorize",
        params={
            "client_id": client_id,
            "redirect_uri": "http://127.0.0.1:9123/cb",
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        },
    )
    ticket = _hidden(auth_get.text, "ticket")
    csrf_tok = _hidden(auth_get.text, "csrf_token")
    consent = client.post(
        "/oauth/authorize",
        data={
            "ticket": ticket,
            "csrf_token": csrf_tok,
            "decision": "approve",
            "agent_name": "revoke-test-agent",
        },
        follow_redirects=False,
    )
    assert consent.status_code == 302
    code = parse_qs(urlparse(consent.headers["location"]).query)["code"][0]
    tok = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": client_id,
            "redirect_uri": "http://127.0.0.1:9123/cb",
            "code_verifier": verifier,
        },
    ).json()

    # Name collision on /oauth/authorize POST rejected with 409 (no silent overwrite).
    dup_consent = client.post(
        "/oauth/authorize",
        data={
            "ticket": ticket,
            "csrf_token": csrf_tok,
            "decision": "approve",
            "agent_name": "revoke-test-agent",
        },
        follow_redirects=False,
    )
    assert dup_consent.status_code == 409
    assert dup_consent.json()["error"] == "agent_name_taken"

    # Revoking the refresh token also revokes all access tokens under the same grant.
    rev = client.post("/oauth/revoke", data={"token": tok["refresh_token"]})
    assert rev.status_code == 200
    after = client.post(
        "/mcp",
        headers={"Authorization": f"Bearer {tok['access_token']}"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert after.status_code == 401

    # Guest human blocked from /oauth/authorize GET with 403.
    inv = auth.create_invite(alice, role="guest")
    auth.redeem_invite(
        token=inv["token"], display_name="Guest", passcode="pass-guest", email="g@example.test"
    )
    _login(client, slug="alpha", identity="g@example.test", passcode="pass-guest")
    guest_auth = client.get(
        "/oauth/authorize",
        params={
            "client_id": client_id,
            "redirect_uri": "http://127.0.0.1:9123/cb",
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        },
    )
    assert guest_auth.status_code == 403

    # /oauth/register rate limit returns 429 + Retry-After when exceeded.
    monkeypatch.setenv("SOURDOUGH_AUTH_RATE_LIMIT", "2")
    config.get_settings.cache_clear()
    # One registration already occurred in this window, so next succeeds and the one after hits 429.
    r2 = client.post(
        "/oauth/register",
        json={"client_name": "Client 2", "redirect_uris": ["http://127.0.0.1:9124/cb"]},
    )
    assert r2.status_code == 201
    r3 = client.post(
        "/oauth/register",
        json={"client_name": "Client 3", "redirect_uris": ["http://127.0.0.1:9125/cb"]},
    )
    assert r3.status_code == 429
    assert "retry-after" in r3.headers

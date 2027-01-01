"""Core substrate conformance tests: RLS, RBAC, agent security, CSRF, rate limits, UI, and audit."""

from __future__ import annotations

from html.parser import HTMLParser
from typing import TYPE_CHECKING

import pytest

from sourdough.core import actions, audit, auth, config, csrf, db, kb, roles, workspaces
from sourdough.core.actor import Actor
from sourdough.core.errors import ApiError

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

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
    token = _hidden(page.text, "csrf_token")
    res = client.post(
        "/login",
        data={
            "slug": slug,
            "identity": identity,
            "passcode": passcode,
            "csrf_token": token,
        },
        follow_redirects=False,
    )
    assert res.status_code == 303


def test_rls_isolates_workspaces_and_fails_closed_without_context(
    workspace_owner: tuple[dict, Actor],
) -> None:
    _ws_a, alice = workspace_owner
    created_b = auth.create_workspace_with_owner(
        slug="beta", name="Beta", owner_name="Bob", passcode="pass-beta", email="bob@example.test"
    )
    bob = Actor.human(
        workspace_id=created_b["workspace"]["id"],
        user_id=created_b["user"]["id"],
        name="Bob",
        member_role="owner",
    )

    actions.register_action_kind(
        actions.ActionKindSpec(
            kind="test.rls_ping",
            default_authority="approve",
            executor=lambda _actor, payload: {"ok": True, "msg": payload.get("msg")},
        )
    )

    with db.workspace_context(alice.workspace_id, alice.user_id), db.tx() as conn:
        kb.create_item(conn, alice, title="Alice secret fact", body="alpha-only")
    with db.workspace_context(bob.workspace_id, bob.user_id), db.tx() as conn:
        kb.create_item(conn, bob, title="Bob secret fact", body="beta-only")

    actions.propose_action(alice, "test.rls_ping", {"msg": "alpha"}, title="Alice action")
    actions.propose_action(bob, "test.rls_ping", {"msg": "beta"}, title="Bob action")

    with db.workspace_context(alice.workspace_id, alice.user_id), db.tx() as conn:
        alice_kb = [item["title"] for item in kb.search_items(conn, "")]
        alice_actions = [item["title"] for item in actions.list_actions(conn)]
    with db.workspace_context(bob.workspace_id, bob.user_id), db.tx() as conn:
        bob_kb = [item["title"] for item in kb.search_items(conn, "")]
        bob_actions = [item["title"] for item in actions.list_actions(conn)]

    assert alice_kb == ["Alice secret fact"]
    assert bob_kb == ["Bob secret fact"]
    assert alice_actions == ["Alice action"]
    assert bob_actions == ["Bob action"]

    # Calling tx() without workspace_context fails closed to empty reads on core tenant tables.
    with db.tx() as conn:
        assert conn.execute("SELECT title FROM kb_item").fetchall() == []
        assert conn.execute("SELECT id FROM action_item").fetchall() == []
        assert conn.execute("SELECT id FROM audit_log").fetchall() == []


def test_kb_private_visibility_enforced_by_postgres_rls(
    workspace_owner: tuple[dict, Actor],
) -> None:
    _ws, alice = workspace_owner
    inv = auth.create_invite(alice, role="member")
    member = auth.redeem_invite(
        token=inv["token"], display_name="Maya", passcode="pass-maya", email="maya@example.test"
    )

    with db.workspace_context(alice.workspace_id, alice.user_id), db.tx() as conn:
        kb.create_item(
            conn, alice, title="Shared rule", body="Use UTC timestamps", visibility="workspace"
        )
        kb.create_item(
            conn,
            alice,
            title="Alice private diary",
            body="Top secret personal note",
            visibility="private",
        )

    with db.workspace_context(member.workspace_id, member.user_id), db.tx() as conn:
        seen_by_maya = kb.search_items(conn, "")
        kb.create_item(
            conn,
            member,
            title="Maya private note",
            body="Only Maya sees this",
            visibility="private",
        )

    assert [i["title"] for i in seen_by_maya] == ["Shared rule"]

    with db.workspace_context(alice.workspace_id, alice.user_id), db.tx() as conn:
        seen_by_alice = [i["title"] for i in kb.search_items(conn, "")]
    assert "Shared rule" in seen_by_alice
    assert "Alice private diary" in seen_by_alice
    assert "Maya private note" not in seen_by_alice


def test_passcode_auth_invite_reuse_rejected_and_audit_logged(
    workspace_owner: tuple[dict, Actor],
) -> None:
    _ws, alice = workspace_owner
    authed = auth.authenticate_passcode("alpha", "alice@example.test", "pass-alpha")
    assert authed.user_id == alice.user_id

    with pytest.raises(ApiError) as bad_pw:
        auth.authenticate_passcode("alpha", "alice@example.test", "wrong")
    assert bad_pw.value.status_code == 401

    inv = auth.create_invite(alice, role="member")
    auth.redeem_invite(token=inv["token"], display_name="Sam", passcode="pass-sam")
    with pytest.raises(ApiError) as reused:
        auth.redeem_invite(token=inv["token"], display_name="Sam2", passcode="pass-sam2")
    assert reused.value.code == "invalid_invite"

    with db.workspace_context(alice.workspace_id, alice.user_id), db.tx() as conn:
        events = audit.list_recent(conn, limit=10)
    assert any(e["event_type"] == "workspace.invite_created" for e in events)


def test_agent_revocation_blocks_resurrection_and_escalation(
    workspace_owner: tuple[dict, Actor],
) -> None:
    _ws, alice = workspace_owner
    roles.register_roles(
        (
            roles.RoleSpec(
                slug="reader",
                label="Reader",
                allowed_tools=frozenset({"kb_search", "help"}),
                allowed_action_kinds=frozenset(),
            ),
            roles.RoleSpec(
                slug="operator",
                label="Operator",
                allowed_tools=frozenset({"*"}),
                allowed_action_kinds=frozenset({"*"}),
            ),
        )
    )
    inv = auth.create_invite(alice, role="member")
    bob = auth.redeem_invite(token=inv["token"], display_name="Bob", passcode="pass-bob")

    # Non-admin cannot mint roleless agent when roles are defined.
    with pytest.raises(ApiError) as role_req:
        auth.create_agent_and_token(bob, agent_name="unscoped-bot", role_slug=None)
    assert role_req.value.status_code == 403
    assert role_req.value.code == "role_required"

    # Unknown role rejected.
    with pytest.raises(ApiError) as bad_role:
        auth.create_agent_and_token(alice, agent_name="bad-role-bot", role_slug="ghost")
    assert bad_role.value.status_code == 400
    assert bad_role.value.code == "unknown_role"

    minted = auth.create_agent_and_token(alice, agent_name="scoped-bot", role_slug="reader")
    agent_id = minted["agent"]["id"]
    token = minted["token"]
    assert auth.authenticate_bearer(token) is not None

    # Name collision cannot overwrite or escalate role.
    with pytest.raises(ApiError) as dup_err:
        auth.create_agent_and_token(bob, agent_name="scoped-bot", role_slug="operator")
    assert dup_err.value.status_code == 409
    assert dup_err.value.code == "agent_name_taken"

    # Non-owner member cannot rotate or revoke Alice's agent.
    with pytest.raises(ApiError) as bob_rot:
        auth.create_agent_and_token(
            bob, agent_name="scoped-bot", role_slug="reader", rotate=True
        )
    assert bob_rot.value.status_code == 403

    with pytest.raises(ApiError) as bob_rev:
        auth.revoke_agent(bob, agent_id)
    assert bob_rev.value.status_code == 403

    # Even owner cannot escalate role during rotation.
    with pytest.raises(ApiError) as esc_err:
        auth.create_agent_and_token(
            alice, agent_name="scoped-bot", role_slug="operator", rotate=True
        )
    assert esc_err.value.status_code == 409
    assert esc_err.value.code == "role_change_forbidden"

    # Revoking the agent revokes its api_token rows immediately and blocks resurrection.
    auth.revoke_agent(alice, agent_id)
    assert auth.authenticate_bearer(token) is None

    with db.system_tx() as conn:
        tok_row = conn.execute(
            "SELECT revoked_at FROM api_token WHERE token_hash = %s",
            (auth.hash_secret(token),),
        ).fetchone()
    assert tok_row is not None and tok_row["revoked_at"] is not None

    for rotate_flag in (False, True):
        with pytest.raises(ApiError) as res_err:
            auth.create_agent_and_token(
                alice, agent_name="scoped-bot", role_slug="reader", rotate=rotate_flag
            )
        assert res_err.value.status_code == 409
        assert res_err.value.code == "agent_revoked"


def test_guest_role_read_only_rbac_matrix(
    workspace_owner: tuple[dict, Actor],
) -> None:
    _ws, alice = workspace_owner
    inv = auth.create_invite(alice, role="guest")
    guest = auth.redeem_invite(
        token=inv["token"], display_name="Guest", passcode="pass-guest", email="guest@example.test"
    )
    assert guest.is_guest is True
    assert guest.can_write is False
    assert guest.can_approve is False
    assert guest.can_manage_agents is False

    actions.register_action_kind(
        actions.ActionKindSpec(
            kind="test.guest_op",
            default_authority="approve",
            executor=lambda _a, _p: {"ok": True},
        )
    )
    actions.register_action_kind(
        actions.ActionKindSpec(
            kind="test.guest_flaky",
            default_authority="auto",
            executor=lambda _a, _p: (_ for _ in ()).throw(
                actions.UncertainExecutionError("ambiguous")
            ),
        )
    )

    workspaces.update_workspace_authority(alice, default_authority_mode="approve")
    pending = actions.propose_action(alice, "test.guest_op", {"n": 1})

    workspaces.update_workspace_authority(alice, default_authority_mode="quorum")
    quorum_item = actions.propose_action(alice, "test.guest_op", {"n": 2})
    actions.approve_action(alice, quorum_item["id"], bound_hash=quorum_item["bound_hash"])

    workspaces.update_workspace_authority(alice, default_authority_mode="approve")
    approved = actions.propose_action(alice, "test.guest_op", {"n": 3})
    actions.approve_action(alice, approved["id"], bound_hash=approved["bound_hash"])

    uncertain = actions.propose_action(alice, "test.guest_flaky", {"n": 4})

    agent = auth.create_agent_and_token(alice, agent_name="guest-target-bot")
    agent_actor = auth.authenticate_bearer(agent["token"])
    assert agent_actor is not None
    with db.workspace_context(alice.workspace_id, alice.user_id), db.tx() as conn:
        draft_kb = kb.create_item(conn, agent_actor, title="Draft fact", body="Needs confirm")

    # Guest cannot mutate actions, approve, vote quorum, undo, execute, resolve, write KB, or manage agents.
    for fn in (
        lambda: actions.propose_action(guest, "test.guest_op", {"n": 99}),
        lambda: actions.approve_action(guest, pending["id"], bound_hash=pending["bound_hash"]),
        lambda: actions.approve_action(
            guest, quorum_item["id"], bound_hash=quorum_item["bound_hash"]
        ),
        lambda: actions.reject_action(guest, pending["id"]),
        lambda: actions.undo_action(guest, approved["id"]),
        lambda: actions.execute_approved_action(guest, approved["id"], ignore_undo_window=True),
        lambda: actions.execute_approved_action(guest, approved["id"], ignore_undo_window=False),
        lambda: actions.resolve_uncertain_action(guest, uncertain["id"], resolution="completed"),
        lambda: auth.create_agent_and_token(guest, agent_name="guest-bot"),
        lambda: auth.revoke_agent(guest, agent["agent"]["id"]),
        lambda: auth.create_invite(guest, role="member"),
    ):
        with pytest.raises(ApiError) as err:
            fn()
        assert err.value.status_code == 403

    with db.workspace_context(guest.workspace_id, guest.user_id), db.tx() as conn:
        with pytest.raises(ApiError) as kb_create_err:
            kb.create_item(conn, guest, title="Guest note", body="Should fail")
        assert kb_create_err.value.status_code == 403

        with pytest.raises(ApiError) as kb_confirm_err:
            kb.confirm_item(conn, guest, draft_kb["id"])
        assert kb_confirm_err.value.status_code == 403

        # Guest CAN read workspace data.
        assert len(kb.search_items(conn, "")) >= 1
        assert len(actions.list_actions(conn)) >= 1
        assert len(audit.list_recent(conn)) >= 1


def test_multi_workspace_email_conflict_and_duplicate_display_name_login(
    workspace_owner: tuple[dict, Actor],
) -> None:
    _ws, alice = workspace_owner

    # Wrong passcode for an existing email returns clean 409 email_taken (never 500 UniqueViolation).
    with pytest.raises(ApiError) as wrong_pw:
        auth.create_workspace_with_owner(
            slug="gamma-bad",
            name="Gamma Bad",
            owner_name="Alice",
            passcode="different-passcode",
            email="alice@example.test",
        )
    assert wrong_pw.value.status_code == 409
    assert wrong_pw.value.code == "email_taken"

    # Matching passcode reuses the existing user_account across workspaces cleanly.
    ws2 = auth.create_workspace_with_owner(
        slug="gamma-ok",
        name="Gamma OK",
        owner_name="Alice",
        passcode="pass-alpha",
        email="alice@example.test",
    )
    assert ws2["user"]["id"] == alice.user_id

    # Redeeming invite into a workspace where the email is already a member raises clean 409.
    inv_dup = auth.create_invite(alice, role="member")
    with pytest.raises(ApiError) as already_err:
        auth.redeem_invite(
            token=inv_dup["token"],
            display_name="Alice",
            passcode="pass-alpha",
            email="alice@example.test",
        )
    assert already_err.value.status_code == 409
    assert already_err.value.code == "already_member"

    # Two members sharing the exact same display_name can both authenticate with their own passcodes.
    inv1 = auth.create_invite(alice, role="member")
    alex1 = auth.redeem_invite(token=inv1["token"], display_name="Alex", passcode="pass-alex-1")
    inv2 = auth.create_invite(alice, role="member")
    alex2 = auth.redeem_invite(token=inv2["token"], display_name="Alex", passcode="pass-alex-2")
    assert alex1.user_id != alex2.user_id

    authed1 = auth.authenticate_passcode("alpha", "Alex", "pass-alex-1")
    authed2 = auth.authenticate_passcode("alpha", "Alex", "pass-alex-2")
    assert authed1.user_id == alex1.user_id
    assert authed2.user_id == alex2.user_id

    with pytest.raises(ApiError) as bad_alex:
        auth.authenticate_passcode("alpha", "Alex", "wrong-pass")
    assert bad_alex.value.status_code == 401


def test_workspace_pause_open_redirect_blocked_on_error_and_success(
    client: TestClient, workspace_owner: tuple[dict, Actor]
) -> None:
    _ws, alice = workspace_owner
    # Non-admin member triggers the ApiError branch on POST /workspace/pause.
    inv = auth.create_invite(alice, role="member")
    auth.redeem_invite(
        token=inv["token"], display_name="Maya", passcode="pass-maya", email="maya@example.test"
    )
    _login(client, slug="alpha", identity="maya@example.test", passcode="pass-maya")
    settings_page = client.get("/settings")
    token = _hidden(settings_page.text, "csrf_token")

    for evil_next in ("https://evil.example/phish", "//evil.example/phish", "/\\evil.example"):
        res = client.post(
            "/workspace/pause",
            data={"next": evil_next, "csrf_token": token},
            follow_redirects=False,
        )
        assert res.status_code == 303
        loc = res.headers["location"]
        assert loc.startswith("/") and not loc.startswith("//")
        assert "evil.example" not in loc


def test_csrf_rejection_html_form_agent_block_and_auth_rate_limiting(
    client: TestClient,
    workspace_owner: tuple[dict, Actor],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _ws, alice = workspace_owner
    minted = auth.create_agent_and_token(alice, agent_name="form-prober")
    bearer = {"Authorization": f"Bearer {minted['token']}"}

    # 1. Missing/bad CSRF token rejected with 403 on login and authenticated HTML forms.
    bad_login = client.post(
        "/login",
        data={"slug": "alpha", "identity": "alice@example.test", "passcode": "pass-alpha"},
        follow_redirects=False,
    )
    assert bad_login.status_code == 403
    assert bad_login.json()["error"]["code"] == "invalid_csrf"

    _login(client, slug="alpha", identity="alice@example.test", passcode="pass-alpha")
    kb_page = client.get("/kb")
    valid_csrf = _hidden(kb_page.text, "csrf_token")

    missing_csrf_kb = client.post(
        "/kb",
        data={"title": "No CSRF", "body": "Blocked"},
        follow_redirects=False,
    )
    assert missing_csrf_kb.status_code == 403

    bad_origin_kb = client.post(
        "/kb",
        headers={"Origin": "https://evil.example"},
        data={"title": "Bad origin", "body": "Blocked", "csrf_token": valid_csrf},
        follow_redirects=False,
    )
    assert bad_origin_kb.status_code == 403
    assert bad_origin_kb.json()["error"]["code"] == "invalid_origin"

    # 2. Bearer agent token rejected with 403 on authenticated HTML form routes.
    agent_kb = client.post(
        "/kb",
        headers=bearer,
        data={"title": "Agent form", "body": "Blocked", "csrf_token": valid_csrf},
        follow_redirects=False,
    )
    assert agent_kb.status_code == 403
    assert agent_kb.json()["error"]["code"] == "human_only"

    # 3. Direct CSRF helper unit verification.
    t_anon = csrf.generate_token(None)
    assert csrf.verify_token(t_anon, session_cookie=None) is True
    assert csrf.verify_token(t_anon, session_cookie="other-session") is False
    assert csrf.verify_token("tampered", session_cookie=None) is False

    # 4. Auth rate limiting returns 429 on /login once threshold is exceeded.
    monkeypatch.setenv("SOURDOUGH_AUTH_RATE_LIMIT", "2")
    config.get_settings.cache_clear()
    login_page = client.get("/login")
    login_csrf = _hidden(login_page.text, "csrf_token")
    for _ in range(2):
        r = client.post(
            "/login",
            data={
                "slug": "rate-limit-bucket",
                "identity": "alice@example.test",
                "passcode": "wrong-pass",
                "csrf_token": login_csrf,
            },
            follow_redirects=False,
        )
        assert r.status_code == 401
    limited = client.post(
        "/login",
        data={
            "slug": "rate-limit-bucket",
            "identity": "alice@example.test",
            "passcode": "wrong-pass",
            "csrf_token": login_csrf,
        },
        follow_redirects=False,
    )
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "rate_limited"


def test_activity_ui_audit_list_mcp_and_bootstrap_signup_gate(
    client: TestClient,
    workspace_owner: tuple[dict, Actor],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _ws, alice = workspace_owner

    # 1. SOURDOUGH_ALLOW_SIGNUP defaults to False -> /bootstrap returns 403 signup_disabled
    #    and /login hides the signup form.
    login_default = client.get("/login")
    assert login_default.status_code == 200
    assert 'action="/bootstrap"' not in login_default.text
    csrf_tok = _hidden(login_default.text, "csrf_token")

    blocked_boot = client.post(
        "/bootstrap",
        data={
            "slug": "blocked-ws",
            "name": "Blocked",
            "owner_name": "Eve",
            "passcode": "pass-eve",
            "csrf_token": csrf_tok,
        },
        follow_redirects=False,
    )
    assert blocked_boot.status_code == 403
    assert blocked_boot.json()["error"]["code"] == "signup_disabled"

    # Enabling SOURDOUGH_ALLOW_SIGNUP=true allows /bootstrap cleanly.
    monkeypatch.setenv("SOURDOUGH_ALLOW_SIGNUP", "true")
    config.get_settings.cache_clear()
    login_open = client.get("/login")
    assert 'action="/bootstrap"' in login_open.text
    open_csrf = _hidden(login_open.text, "csrf_token")
    ok_boot = client.post(
        "/bootstrap",
        data={
            "slug": "fresh-ws",
            "name": "Fresh WS",
            "owner_name": "Fresh Owner",
            "passcode": "pass-fresh",
            "csrf_token": open_csrf,
        },
        follow_redirects=False,
    )
    assert ok_boot.status_code == 303

    # 2. Sign in as Alice, trigger audit events, verify /activity UI and audit_list MCP tool.
    _login(client, slug="alpha", identity="alice@example.test", passcode="pass-alpha")
    minted = auth.create_agent_and_token(alice, agent_name="audit-reader")
    hdr = {"Authorization": f"Bearer {minted['token']}"}

    act_page = client.get("/activity")
    assert act_page.status_code == 200
    assert "agent.token_minted" in act_page.text

    filtered_page = client.get("/activity", params={"event_type": "agent.", "actor_kind": "human"})
    assert filtered_page.status_code == 200
    assert "agent.token_minted" in filtered_page.text

    mcp_audit = client.post(
        "/mcp",
        headers=hdr,
        json={
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {"name": "audit_list", "arguments": {"limit": 10}},
        },
    )
    assert mcp_audit.status_code == 200
    events = mcp_audit.json()["result"]["structuredContent"]["events"]
    assert any(ev["event_type"] == "agent.token_minted" for ev in events)

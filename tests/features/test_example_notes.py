"""End-to-end walkthrough and RBAC tests for the `example_notes` starter slice."""

from __future__ import annotations

from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient

from sourdough.core import auth, roles
from sourdough.core.actor import Actor
from sourdough.core.errors import ApiError
from sourdough.features.example_notes import service as notes_service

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


def test_hello_world_slice_end_to_end_web_and_mcp(
    client: TestClient, workspace_owner: tuple[dict, Actor]
) -> None:
    _ws, alice = workspace_owner

    # Health endpoint works cleanly
    hz = client.get("/healthz")
    assert hz.status_code == 200
    assert hz.json()["ok"] is True

    # Sign in via HTML form with signed CSRF token
    _login(client, slug="alpha", identity="alice@example.test", passcode="pass-alpha")

    # Create note via HTML form and view on /notes
    notes_page = client.get("/notes")
    assert notes_page.status_code == 200
    notes_csrf = _hidden(notes_page.text, "csrf_token")

    c = client.post(
        "/notes",
        data={
            "title": "Hello World",
            "body": "Plain starter note",
            "tags": "hello, demo",
            "csrf_token": notes_csrf,
        },
        follow_redirects=False,
    )
    assert c.status_code == 303
    page = client.get("/notes")
    assert page.status_code == 200
    assert "Hello World" in page.text

    # Agent connects via MCP, reads notes, and proposes a gated dispatch
    minted = auth.create_agent_and_token(alice, agent_name="mcp-demo")
    hdr = {"Authorization": f"Bearer {minted['token']}"}

    listed = client.post(
        "/mcp",
        headers=hdr,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "note_list", "arguments": {}},
        },
    )
    notes = listed.json()["result"]["structuredContent"]["notes"]
    assert len(notes) == 1
    note_id = notes[0]["id"]

    proposed = client.post(
        "/mcp",
        headers=hdr,
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "note_propose_dispatch",
                "arguments": {
                    "note_id": note_id,
                    "recipient": "team@example.test",
                    "summary": "Hello World summary",
                },
            },
        },
    )
    action = proposed.json()["result"]["structuredContent"]["action"]
    assert action["status"] == "pending"

    # Human approves via /queue and clicks Run now
    q_page = client.get("/queue")
    assert q_page.status_code == 200
    assert action["bound_hash"][:12] in q_page.text
    q_csrf = _hidden(q_page.text, "csrf_token")

    app_res = client.post(
        f"/queue/{action['id']}/approve",
        data={"bound_hash": action["bound_hash"], "csrf_token": q_csrf},
        follow_redirects=False,
    )
    assert app_res.status_code == 303

    q_after = client.get("/queue")
    q_csrf2 = _hidden(q_after.text, "csrf_token")
    run_res = client.post(
        f"/queue/{action['id']}/execute",
        data={"csrf_token": q_csrf2},
        follow_redirects=False,
    )
    assert run_res.status_code == 303

    # Executed dispatch appears on /notes and /api/notes
    api_notes = client.get("/api/notes")
    assert api_notes.status_code == 200
    assert len(api_notes.json()["dispatches"]) == 1
    assert api_notes.json()["dispatches"][0]["recipient"] == "team@example.test"


def test_readonly_agent_and_guest_blocked_on_notes_rest_and_forms(
    client: TestClient, workspace_owner: tuple[dict, Actor]
) -> None:
    _ws, alice = workspace_owner
    note = notes_service.create_note(alice, title="Existing", body="Seed note")

    roles.register_roles(
        (
            roles.RoleSpec(
                slug="reader",
                label="Reader",
                allowed_tools=frozenset({"note_list", "kb_search", "help"}),
                allowed_action_kinds=frozenset(),
            ),
        )
    )
    minted = auth.create_agent_and_token(alice, agent_name="reader-bot", role_slug="reader")
    hdr = {"Authorization": f"Bearer {minted['token']}"}

    # Read-only agent can GET /api/notes, but gets 403 on all REST mutations and HTML forms.
    ok_get = client.get("/api/notes", headers=hdr)
    assert ok_get.status_code == 200
    assert len(ok_get.json()["notes"]) == 1

    assert (
        client.post("/api/notes", headers=hdr, json={"title": "Nope", "body": ""}).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/notes/{note['id']}", headers=hdr, json={"title": "Nope"}
        ).status_code
        == 403
    )
    assert client.delete(f"/api/notes/{note['id']}", headers=hdr).status_code == 403
    assert (
        client.post(
            f"/api/notes/{note['id']}/dispatch",
            headers=hdr,
            json={"recipient": "a@b.test", "summary": "Nope"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/notes",
            headers=hdr,
            data={"title": "Agent HTML", "body": "Blocked"},
            follow_redirects=False,
        ).status_code
        == 403
    )

    # Guest human can list notes, but gets 403 on every notes mutation.
    inv = auth.create_invite(alice, role="guest")
    guest = auth.redeem_invite(
        token=inv["token"], display_name="Guest", passcode="pass-guest", email="guest@example.test"
    )
    assert len(notes_service.list_notes(guest)) == 1
    for fn in (
        lambda: notes_service.create_note(guest, title="Guest note"),
        lambda: notes_service.update_note(guest, note["id"], title="Edited"),
        lambda: notes_service.delete_note(guest, note["id"]),
        lambda: notes_service.propose_dispatch(
            guest, note_id=note["id"], recipient="a@b.test", summary="Nope"
        ),
    ):
        with pytest.raises(ApiError) as err:
            fn()
        assert err.value.status_code == 403

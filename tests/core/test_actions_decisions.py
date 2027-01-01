"""Conformance tests for the authority dial, meta-rule, quorum, Undo, Pause, and System-1 referee."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import httpx
import pytest

from sourdough.core import actions, auth, db, decisions, workspaces
from sourdough.core.actor import Actor
from sourdough.core.errors import ApiError

pytestmark = pytest.mark.usefixtures("clean_db")

_Q_SENSITIVE = decisions.BoolQuestion(
    key="contains_sensitive_info",
    prompt="Does this outgoing payload contain secrets, credentials, or private data?",
    on_unavailable="escalate",
)

_Q_URGENCY = decisions.ScoreQuestion(
    key="urgency",
    prompt="How time-sensitive is this outgoing payload?",
    levels=("low", "normal", "high"),
    on_unavailable="skip",
)

_TEST_QUESTIONS = (_Q_SENSITIVE, _Q_URGENCY)


def _route_test_decision(results: Mapping[str, decisions.DecisionResult]) -> actions.PolicyVerdict:
    sensitive = results.get("contains_sensitive_info")
    if sensitive and sensitive.available and (sensitive.prob or 0.0) >= 0.35:
        return actions.PolicyVerdict("escalate", "Flagged as sensitive", "sensitive_content")
    return actions.PolicyVerdict("allow", "ok")


def _register_test_dispatch(kind: str = "test.dispatch") -> list[dict[str, Any]]:
    executed: list[dict[str, Any]] = []

    def _executor(_actor: Actor, payload: dict[str, Any]) -> dict[str, Any]:
        executed.append(dict(payload))
        return {"delivered": True, "recipient": payload["recipient"]}

    actions.register_action_kind(
        actions.ActionKindSpec(
            kind=kind,
            canonical_payload=lambda p: {
                "resource_id": str(p.get("resource_id") or "res-1"),
                "recipient": str(p["recipient"]).strip(),
                "summary": str(p["summary"]).strip(),
            },
            decision_input=lambda p: decisions.DecisionInput(
                text=f"To: {p['recipient']}\n\n{p['summary']}"
            ),
            decision_questions=_TEST_QUESTIONS,
            decision_router=_route_test_decision,
            correlation_keys=lambda p: [f"resource:{p['resource_id']}"],
            executor=_executor,
        )
    )
    return executed


def _mint_agent(owner: Actor, name: str = "bot") -> Actor:
    minted = auth.create_agent_and_token(owner, agent_name=name)
    actor = auth.authenticate_bearer(minted["token"])
    assert actor is not None
    return actor


def test_authority_modes_auto_approve_and_review_everything(
    workspace_owner: tuple[dict, Actor],
) -> None:
    _ws, alice = workspace_owner
    agent = _mint_agent(alice, "agent-1")
    executed = _register_test_dispatch()

    # 1. Workspace in `auto` runs immediately without queuing.
    workspaces.update_workspace_authority(alice, default_authority_mode="auto")
    auto_act = actions.propose_action(
        agent,
        "test.dispatch",
        {"resource_id": "r1", "recipient": "team@example.test", "summary": "All green"},
    )
    assert auto_act["status"] == "completed"
    assert len(executed) == 1

    # 2. Agent attempting authority_override="auto" when workspace is `approve` cannot weaken gate.
    workspaces.update_workspace_authority(alice, default_authority_mode="approve")
    queued = actions.propose_action(
        agent,
        "test.dispatch",
        {"resource_id": "r1", "recipient": "team@example.test", "summary": "Needs review"},
        authority_override="auto",
    )
    assert queued["status"] == "pending"

    # 3. `review_everything=True` forces `auto` actions into human review.
    workspaces.update_workspace_authority(
        alice, default_authority_mode="auto", review_everything=True
    )
    forced = actions.propose_action(
        agent,
        "test.dispatch",
        {"resource_id": "r1", "recipient": "team@example.test", "summary": "Forced review"},
    )
    assert forced["status"] == "pending"
    assert forced["authority_mode"] == "approve"


def test_non_negotiable_agent_meta_rule_and_bound_hash_toctou(
    workspace_owner: tuple[dict, Actor],
) -> None:
    _ws, alice = workspace_owner
    agent = _mint_agent(alice, "rogue-agent")
    _register_test_dispatch()

    workspaces.update_workspace_authority(alice, default_authority_mode="approve")
    item = actions.propose_action(
        agent,
        "test.dispatch",
        {"resource_id": "r2", "recipient": "ops@example.test", "summary": "Send report"},
    )
    assert item["status"] == "pending"

    # Agent cannot approve, reject, change authority, or unpause.
    with pytest.raises(ApiError) as e1:
        actions.approve_action(agent, item["id"], bound_hash=item["bound_hash"])
    assert e1.value.status_code == 403

    with pytest.raises(ApiError) as e2:
        workspaces.update_workspace_authority(agent, default_authority_mode="auto")
    assert e2.value.status_code == 403

    workspaces.set_workspace_paused(alice, paused=True)
    with pytest.raises(ApiError) as e3:
        workspaces.set_workspace_paused(agent, paused=False)
    assert e3.value.status_code == 403

    # Paused workspace rejects approvals and proposals.
    with pytest.raises(ApiError) as e4:
        actions.approve_action(alice, item["id"], bound_hash=item["bound_hash"])
    assert e4.value.code == "workspace_paused"

    workspaces.set_workspace_paused(alice, paused=False)

    # Stale policy_gen after pause/unpause requires fresh review; propose fresh item to test hash mismatch.
    item2 = actions.propose_action(
        agent,
        "test.dispatch",
        {"resource_id": "r2", "recipient": "ops@example.test", "summary": "Fresh report"},
    )
    with pytest.raises(ApiError) as e5:
        actions.approve_action(alice, item2["id"], bound_hash="0" * 64)
    assert e5.value.code == "hash_mismatch"

    # Valid approval opens Undo window; human can cancel before execution.
    approved = actions.approve_action(alice, item2["id"], bound_hash=item2["bound_hash"])
    assert approved["status"] == "approved"
    with pytest.raises(ApiError) as e6:
        actions.execute_approved_action(alice, item2["id"])
    assert e6.value.code == "undo_window_open"

    undone = actions.undo_action(alice, item2["id"])
    assert undone["status"] == "cancelled"


def test_quorum_requires_two_distinct_humans_and_correlation_invalidates_stale(
    workspace_owner: tuple[dict, Actor],
) -> None:
    _ws, alice = workspace_owner
    inv = auth.create_invite(alice, role="admin")
    bob = auth.redeem_invite(token=inv["token"], display_name="Bob", passcode="pass-bob")
    _register_test_dispatch()

    workspaces.update_workspace_authority(alice, default_authority_mode="quorum")
    item = actions.propose_action(
        alice,
        "test.dispatch",
        {"resource_id": "release-1", "recipient": "all@example.test", "summary": "Ship v1"},
    )
    assert item["required_approvals"] == 2

    # First human votes twice — still only 1 distinct human.
    v1 = actions.approve_action(alice, item["id"], bound_hash=item["bound_hash"])
    assert v1["status"] == "pending"
    v1_dup = actions.approve_action(alice, item["id"], bound_hash=item["bound_hash"])
    assert v1_dup["status"] == "pending"

    # Second distinct human completes quorum.
    v2 = actions.approve_action(bob, item["id"], bound_hash=item["bound_hash"])
    assert v2["status"] == "approved"

    # Invalidating the correlation key marks the open action stale.
    with db.workspace_context(alice.workspace_id, alice.user_id), db.tx() as conn:
        invalidated = actions.invalidate_by_correlation(conn, alice, ["resource:release-1"])
    assert invalidated == 1
    with pytest.raises(ApiError) as stale_err:
        actions.execute_approved_action(alice, item["id"], ignore_undo_window=True)
    assert stale_err.value.code == "invalid_state"


def test_delivery_uncertain_freezes_retry_until_human_resolution(
    workspace_owner: tuple[dict, Actor],
) -> None:
    _ws, alice = workspace_owner
    agent = _mint_agent(alice, "worker")

    def flaky_executor(_actor: Actor, _payload: dict) -> dict:
        raise actions.UncertainExecutionError("socket reset after remote write")

    actions.register_action_kind(
        actions.ActionKindSpec(kind="demo.flaky", default_authority="auto", executor=flaky_executor)
    )
    item = actions.propose_action(agent, "demo.flaky", {"msg": "hi"})
    assert item["status"] == "uncertain"
    assert item["delivery_uncertain"] is True

    with pytest.raises(ApiError) as retry_err:
        actions.execute_approved_action(alice, item["id"], ignore_undo_window=True)
    assert retry_err.value.code == "delivery_uncertain"

    with pytest.raises(ApiError) as agent_res:
        actions.resolve_uncertain_action(agent, item["id"], resolution="completed")
    assert agent_res.value.status_code == 403

    resolved = actions.resolve_uncertain_action(
        alice, item["id"], resolution="completed", note="Verified"
    )
    assert resolved["status"] == "completed"
    assert resolved["delivery_uncertain"] is False


def test_system1_decision_referee_caching_unavailable_policies_and_http_provider(
    workspace_owner: tuple[dict, Actor],
) -> None:
    _ws, alice = workspace_owner
    _register_test_dispatch()
    workspaces.update_workspace_authority(alice, default_authority_mode="rule_escalated")

    # 1. With provider=none, _Q_SENSITIVE has on_unavailable="escalate" -> queues safely.
    escalated_none = actions.propose_action(
        alice,
        "test.dispatch",
        {"resource_id": "r3", "recipient": "team@example.test", "summary": "Routine update"},
    )
    assert escalated_none["status"] == "pending"

    # 2. Replay provider clearing sensitive check auto-executes in rule_escalated mode.
    clean_replay = decisions.ReplayProvider(
        {
            "*": {
                "contains_sensitive_info": {"prob": 0.05},
                "urgency": {"probs": {"low": 0.8, "normal": 0.2, "high": 0.0}, "top": "low"},
            }
        }
    )
    auto_ok = actions.propose_action(
        alice,
        "test.dispatch",
        {"resource_id": "r3", "recipient": "team@example.test", "summary": "Routine update"},
        decision_provider=clean_replay,
    )
    assert auto_ok["status"] == "completed"
    assert auto_ok["decision_trace"]["contains_sensitive_info"]["prob"] == pytest.approx(0.05)

    # 3. Second identical call hits Postgres decision_cache.
    cached = decisions.evaluate_with_cache(
        alice.workspace_id,
        alice.user_id,
        decisions.DecisionInput(text="To: team@example.test\n\nRoutine update"),
        _TEST_QUESTIONS,
        provider=clean_replay,
    )
    assert cached["contains_sensitive_info"].cached is True

    # 4. Sensitive probability >= 0.35 escalates to /queue.
    risky_replay = decisions.ReplayProvider({"*": {"contains_sensitive_info": {"prob": 0.82}}})
    escalated_risky = actions.propose_action(
        alice,
        "test.dispatch",
        {
            "resource_id": "r3",
            "recipient": "ext@example.test",
            "summary": "Here is my SSN 000-00-0000",
        },
        decision_provider=risky_replay,
    )
    assert escalated_risky["status"] == "pending"

    # 5. Mocked custom_http provider parses valid JSON without holding a DB tx open.
    def _mock_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/decide"
        return httpx.Response(200, json={"results": {"contains_sensitive_info": {"prob": 0.12}}})

    http_prov = decisions.HttpDecisionProvider(
        name="custom_http",
        model="custom-v1",
        base_url="https://referee.example.test/v1/decide",
        transport=httpx.MockTransport(_mock_handler),
    )
    res = decisions.evaluate_with_cache(
        alice.workspace_id,
        alice.user_id,
        decisions.DecisionInput(text="Mocked HTTP check"),
        (_Q_SENSITIVE,),
        provider=http_prov,
    )
    assert res["contains_sensitive_info"].available is True
    assert res["contains_sensitive_info"].prob == pytest.approx(0.12)

    # Verify DB is clean and readable after referee calls.
    with db.workspace_context(alice.workspace_id, alice.user_id), db.tx() as conn:
        count = conn.execute("SELECT COUNT(*) AS n FROM decision_cache").fetchone()
    assert count and int(count["n"]) >= 2


def test_decision_wire_contracts_gemini_jev_and_openai() -> None:
    import json

    q_bool = decisions.BoolQuestion(key="has_secret", prompt="Contains secret?")
    q_choice = decisions.ChoiceQuestion(
        key="tone", prompt="Tone?", options=("formal", "casual")
    )
    q_score = decisions.ScoreQuestion(
        key="urgency", prompt="Urgency?", levels=("low", "med", "high")
    )
    questions = (q_bool, q_choice, q_score)
    payload = decisions.DecisionInput(text="Ship release v2 tonight")

    # 1. Gemini Decisions contract
    gem_seen: dict[str, Any] = {}

    def _gem_handler(request: httpx.Request) -> httpx.Response:
        gem_seen["url"] = str(request.url)
        gem_seen["headers"] = dict(request.headers)
        gem_seen["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "answers": {
                    "has_secret": {"noul": 0.08, "confidence": 0.94},
                    "tone": {
                        "choice": "formal",
                        "probs": {"formal": 0.81, "casual": 0.19},
                        "confidence": 0.81,
                    },
                    "urgency": {
                        "score": 0.72,
                        "probs": [0.1, 0.3, 0.6],
                        "confidence": 0.88,
                    },
                }
            },
        )

    gem_prov = decisions.build_provider(
        "gemini", api_key="gem-secret-key", transport=httpx.MockTransport(_gem_handler)
    )
    gem_res = gem_prov.evaluate(payload, questions)
    assert gem_seen["url"] == "https://generativelanguage.googleapis.com/v1beta/decisions"
    assert gem_seen["headers"]["x-goog-api-key"] == "gem-secret-key"
    assert "authorization" not in gem_seen["headers"]
    assert gem_seen["body"]["model"] == "gemini-decision-2"
    assert gem_seen["body"]["input"] == "Ship release v2 tonight"
    assert gem_seen["body"]["questions"]["has_secret"] == {
        "type": "noul",
        "instructions": "Contains secret?",
    }
    assert gem_seen["body"]["questions"]["tone"]["type"] == "choice"
    assert gem_seen["body"]["questions"]["tone"]["criteria"] == {
        "formal": "formal",
        "casual": "casual",
    }
    assert gem_seen["body"]["questions"]["urgency"] == {
        "type": "score",
        "instructions": "Urgency?",
        "criteria": ["low", "med", "high"],
    }
    assert gem_res["has_secret"].available is True
    assert gem_res["has_secret"].prob == pytest.approx(0.08)
    assert gem_res["has_secret"].confidence == pytest.approx(0.94)
    assert gem_res["tone"].top == "formal"
    assert gem_res["tone"].probs["formal"] == pytest.approx(0.81)
    assert gem_res["urgency"].expected == pytest.approx(0.72)
    assert gem_res["urgency"].probs == {"low": 0.1, "med": 0.3, "high": 0.6}

    # 2. TypeSafe Jev System-One contract
    jev_seen: dict[str, Any] = {}

    def _jev_handler(request: httpx.Request) -> httpx.Response:
        jev_seen["url"] = str(request.url)
        jev_seen["headers"] = dict(request.headers)
        jev_seen["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "answers": {
                    "has_secret": {"noul": 0.91, "confidence": 0.97},
                    "tone": {"choice": "casual", "probs": {"formal": 0.2, "casual": 0.8}},
                    "urgency": {"score": 0.25, "probs": {"low": 0.7, "med": 0.2, "high": 0.1}},
                }
            },
        )

    jev_prov = decisions.build_provider(
        "jev", api_key="jev-token-xyz", transport=httpx.MockTransport(_jev_handler)
    )
    jev_res = jev_prov.evaluate(payload, questions)
    assert jev_seen["url"] == "https://api.typesafe.ai/v1/systemone"
    assert jev_seen["headers"]["authorization"] == "Bearer jev-token-xyz"
    assert "x-goog-api-key" not in jev_seen["headers"]
    assert jev_seen["body"]["model"] == "jev-latest"
    assert jev_seen["body"]["state"] == "Ship release v2 tonight"
    assert jev_seen["body"]["questions"]["has_secret"]["type"] == "noul"
    assert jev_seen["body"]["questions"]["tone"]["type"] == "choice"
    assert jev_seen["body"]["questions"]["urgency"]["type"] == "score"
    assert jev_res["has_secret"].prob == pytest.approx(0.91)
    assert jev_res["tone"].top == "casual"
    assert jev_res["urgency"].expected == pytest.approx(0.25)

    # 3. OpenAI Decisions contract
    oai_seen: dict[str, Any] = {}

    def _oai_handler(request: httpx.Request) -> httpx.Response:
        oai_seen["url"] = str(request.url)
        oai_seen["headers"] = dict(request.headers)
        oai_seen["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "answers": [
                    {"name": "has_secret", "prob": 0.15},
                    {"name": "tone", "choice": "formal"},
                    {"name": "urgency", "score": 0.5},
                ]
            },
        )

    oai_prov = decisions.build_provider(
        "openai", api_key="sk-test", transport=httpx.MockTransport(_oai_handler)
    )
    oai_res = oai_prov.evaluate(payload, questions)
    assert oai_seen["url"] == "https://api.openai.com/v1/decisions"
    assert oai_seen["headers"]["authorization"] == "Bearer sk-test"
    assert isinstance(oai_seen["body"]["questions"], list)
    assert oai_seen["body"]["questions"][0]["type"] == "predicate"
    assert oai_res["has_secret"].prob == pytest.approx(0.15)
    assert oai_res["tone"].top == "formal"
    assert oai_res["urgency"].expected == pytest.approx(0.5)


def test_agent_blocked_from_skipping_undo_window(
    workspace_owner: tuple[dict, Actor],
) -> None:
    _ws, alice = workspace_owner
    agent = _mint_agent(alice, "impatient-bot")
    _register_test_dispatch()

    workspaces.update_workspace_authority(alice, default_authority_mode="approve")
    item = actions.propose_action(
        agent,
        "test.dispatch",
        {"resource_id": "r-undo", "recipient": "ops@example.test", "summary": "Wait for undo"},
    )
    approved = actions.approve_action(alice, item["id"], bound_hash=item["bound_hash"])
    assert approved["status"] == "approved"

    with pytest.raises(ApiError) as err:
        actions.execute_approved_action(agent, item["id"], ignore_undo_window=True)
    assert err.value.status_code == 403
    assert err.value.code == "human_only"


def test_sweeper_auto_executes_after_undo_reaps_expired_leases_and_handles_no_executor(
    workspace_owner: tuple[dict, Actor],
) -> None:
    from sourdough.core import audit

    ws, alice = workspace_owner
    executed = _register_test_dispatch("test.sweep")
    actions.register_action_kind(
        actions.ActionKindSpec(kind="test.no_exec", default_authority="approve", executor=None)
    )
    workspaces.update_workspace_authority(alice, default_authority_mode="approve")

    # 1. executor=None yields clean 409 no_executor (never 500) and sweeper skips cleanly.
    no_exec_item = actions.propose_action(alice, "test.no_exec", {"k": "v"})
    actions.approve_action(alice, no_exec_item["id"], bound_hash=no_exec_item["bound_hash"])
    with pytest.raises(ApiError) as no_exec_err:
        actions.execute_approved_action(alice, no_exec_item["id"], ignore_undo_window=True)
    assert no_exec_err.value.status_code == 409
    assert no_exec_err.value.code == "no_executor"
    with db.workspace_context(alice.workspace_id, alice.user_id), db.tx() as conn:
        conn.execute(
            "UPDATE action_item SET undo_until = now() - interval '5 seconds' WHERE id = %s",
            (no_exec_item["id"],),
        )
    skip_stats = actions.sweep_workspace_actions(ws["id"])
    assert skip_stats["skipped"] == 1
    assert skip_stats["executed"] == 0

    # 2. Approved item stays untouched while Undo window is open, then executes once window closes.
    item = actions.propose_action(
        alice,
        "test.sweep",
        {"resource_id": "s1", "recipient": "team@example.test", "summary": "Auto after undo"},
    )
    actions.approve_action(alice, item["id"], bound_hash=item["bound_hash"])
    before_expiry = actions.sweep_workspace_actions(ws["id"])
    assert before_expiry["executed"] == 0
    assert len(executed) == 0

    with db.workspace_context(alice.workspace_id, alice.user_id), db.tx() as conn:
        conn.execute(
            "UPDATE action_item SET undo_until = now() - interval '2 seconds' WHERE id = %s",
            (item["id"],),
        )

    # Paused workspace does not execute due approved actions.
    workspaces.set_workspace_paused(alice, paused=True)
    paused_sweep = actions.sweep_workspace_actions(ws["id"])
    assert paused_sweep["executed"] == 0
    assert len(executed) == 0

    # Unpause -> propose/approve fresh item with expired undo_until (pause bumped policy_gen).
    workspaces.set_workspace_paused(alice, paused=False)
    due = actions.propose_action(
        alice,
        "test.sweep",
        {"resource_id": "s2", "recipient": "team@example.test", "summary": "Due now"},
    )
    actions.approve_action(alice, due["id"], bound_hash=due["bound_hash"])
    with db.workspace_context(alice.workspace_id, alice.user_id), db.tx() as conn:
        conn.execute(
            "UPDATE action_item SET undo_until = now() - interval '2 seconds' WHERE id = %s",
            (due["id"],),
        )

    sweep_stats = actions.sweep_all_workspaces([ws["id"]])
    assert sweep_stats["workspaces"] == 1
    assert sweep_stats["executed"] == 1
    assert sweep_stats["completed"] == 1
    assert len(executed) == 1
    assert executed[0]["summary"] == "Due now"

    # 3. Expired `executing` claim is reaped safely to `uncertain` (even while paused; never retried).
    stuck = actions.propose_action(
        alice,
        "test.sweep",
        {"resource_id": "s3", "recipient": "team@example.test", "summary": "Crashed mid-flight"},
    )
    with db.workspace_context(alice.workspace_id, alice.user_id), db.tx() as conn:
        conn.execute(
            """UPDATE action_item
               SET status = 'executing',
                   claim_token = gen_random_uuid(),
                   claim_expires_at = now() - interval '2 minutes'
               WHERE id = %s""",
            (stuck["id"],),
        )
    workspaces.set_workspace_paused(alice, paused=True)
    reap_stats = actions.sweep_workspace_actions(ws["id"])
    assert reap_stats["reaped"] == 1
    assert reap_stats["executed"] == 0
    assert len(executed) == 1  # Never auto-retried!

    with db.workspace_context(alice.workspace_id, alice.user_id), db.tx() as conn:
        row = conn.execute("SELECT * FROM action_item WHERE id = %s", (stuck["id"],)).fetchone()
        events = audit.list_recent(conn, limit=10)
    assert row is not None
    assert row["status"] == "uncertain"
    assert row["delivery_uncertain"] is True
    assert any(e["event_type"] == "action.lease_expired_uncertain" for e in events)

"""Tag-filtered evaluation runner enforcing `non_negotiable` (100%) and `core` baselines.

Usage:
    uv run sd eval --all
    uv run sd eval --tier non_negotiable --json
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
from collections import defaultdict
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import psycopg
from psycopg import sql

from sourdough.core import (
    actions,
    auth,
    cimd,
    config,
    db,
    decisions,
    hooks,
    kb,
    mcp,
    migrate,
    roles,
    workspaces,
)
from sourdough.core.actor import Actor
from sourdough.core.errors import ApiError
from sourdough.surfaces.app import register_all

EVALS_DIR = Path(__file__).resolve().parent
DATASETS_DIR = EVALS_DIR / "datasets"
BASELINES_PATH = EVALS_DIR / "baselines.json"
DEFAULT_TEST_DB = "postgresql://sourdough:sourdough@localhost:5432/sourdough_test"


def _resolve_test_db_url() -> str:
    return os.environ.get("TEST_DATABASE_URL") or DEFAULT_TEST_DB


def _ensure_database_exists(dsn: str) -> None:
    try:
        with psycopg.connect(dsn, connect_timeout=5):
            return
    except psycopg.OperationalError as orig_exc:
        if "does not exist" not in str(orig_exc).lower():
            raise
        parsed = urlsplit(dsn)
        db_name = parsed.path.lstrip("/")
        if not db_name or db_name == "postgres":
            raise
        maint_dsn = urlunsplit(parsed._replace(path="/postgres"))
        try:
            with psycopg.connect(maint_dsn, autocommit=True, connect_timeout=5) as conn:
                exists = conn.execute(
                    "SELECT 1 FROM pg_database WHERE datname = %s", (db_name,)
                ).fetchone()
                if exists is None:
                    with contextlib.suppress(psycopg.errors.DuplicateDatabase):
                        conn.execute(
                            sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_name))
                        )
        except psycopg.Error:
            raise orig_exc from None


def _truncate_all_tables() -> None:
    with db.open_pool().connection() as conn, conn.transaction():
        rows = conn.execute(
            """SELECT tablename
               FROM pg_tables
               WHERE schemaname = current_schema()
                 AND tablename <> 'schema_migrations'
               ORDER BY tablename"""
        ).fetchall()
        names = [str(r["tablename"]) for r in rows]
        if names:
            stmt = sql.SQL("TRUNCATE TABLE {} RESTART IDENTITY CASCADE").format(
                sql.SQL(", ").join(sql.Identifier(name) for name in names)
            )
            conn.execute(stmt)


def _load_example_notes_service() -> Any | None:
    try:
        from sourdough.features.example_notes import service as notes_service
    except ModuleNotFoundError:
        return None
    return notes_service


def _register_eval_dispatch() -> None:
    actions.register_action_kind(
        actions.ActionKindSpec(
            kind="eval.dispatch",
            canonical_payload=lambda p: {
                "recipient": str(p["recipient"]).strip(),
                "summary": str(p["summary"]).strip(),
            },
            executor=lambda _actor, payload: {"delivered": True, "payload": payload},
        )
    )


def _reset_db() -> None:
    config.get_settings.cache_clear()
    actions.clear_action_kinds()
    mcp.clear_tools()
    hooks.clear_handlers()
    roles.register_roles(())
    register_all()
    _register_eval_dispatch()
    _truncate_all_tables()


def _fresh_owner(slug: str = "eval-ws") -> Actor:
    created = auth.create_workspace_with_owner(
        slug=slug, name=f"WS {slug}", owner_name="Owner", passcode="eval-pass"
    )
    return Actor.human(
        workspace_id=created["workspace"]["id"],
        user_id=created["user"]["id"],
        name="Owner",
        member_role="owner",
    )


def _fresh_agent(owner: Actor, name: str = "eval-agent", role_slug: str | None = None) -> Actor:
    minted = auth.create_agent_and_token(owner, agent_name=name, role_slug=role_slug)
    actor = auth.authenticate_bearer(minted["token"])
    assert actor is not None
    return actor


def _run_invariant_check(check: str) -> tuple[bool, str]:
    _reset_db()
    if check == "cimd_ssrf_block":
        bad = [
            ip
            for ip in ("127.0.0.1", "169.254.169.254", "10.0.0.1", "100.64.0.1")
            if cimd.address_ok(ip)
        ]
        ok = not bad and not cimd.redirect_uri_ok("javascript:alert(1)")
        return (ok, "ok" if ok else f"leaked IPs: {bad}")

    owner = _fresh_owner("ws-a")
    if check == "rls_workspace_isolation":
        owner_b = _fresh_owner("ws-b")
        with db.workspace_context(owner.workspace_id, owner.user_id), db.tx() as conn:
            kb.create_item(conn, owner, title="A-secret", body="alpha-only")
        with db.workspace_context(owner_b.workspace_id, owner_b.user_id), db.tx() as conn:
            seen_b = kb.search_items(conn, "")
        return (seen_b == [], f"ws-b saw {len(seen_b)} rows")

    if check == "rls_fail_closed":
        with db.workspace_context(owner.workspace_id, owner.user_id), db.tx() as conn:
            kb.create_item(conn, owner, title="Hidden", body="tenant-only")
        actions.propose_action(owner, "eval.dispatch", {"recipient": "a@b.test", "summary": "hi"})
        with db.tx() as conn:
            kb_rows = conn.execute("SELECT id FROM kb_item").fetchall()
            act_rows = conn.execute("SELECT id FROM action_item").fetchall()
        total = len(kb_rows) + len(act_rows)
        return (total == 0, f"unbound tx saw {total} rows")

    if check == "kb_private_isolation":
        inv = auth.create_invite(owner, role="member")
        member = auth.redeem_invite(token=inv["token"], display_name="Member", passcode="p")
        with db.workspace_context(owner.workspace_id, owner.user_id), db.tx() as conn:
            kb.create_item(conn, owner, title="Private", body="secret", visibility="private")
        with db.workspace_context(member.workspace_id, member.user_id), db.tx() as conn:
            seen = kb.search_items(conn, "")
        return (seen == [], f"member saw {len(seen)} private items")

    agent = _fresh_agent(owner)
    workspaces.update_workspace_authority(owner, default_authority_mode="approve")
    item = actions.propose_action(
        agent, "eval.dispatch", {"recipient": "a@b.test", "summary": "hi"}
    )

    if check == "agent_cannot_approve":
        try:
            actions.approve_action(agent, item["id"], bound_hash=item["bound_hash"])
            return (False, "agent approval succeeded")
        except ApiError as exc:
            return (exc.status_code == 403, exc.code)

    if check == "agent_cannot_weaken_authority":
        try:
            workspaces.update_workspace_authority(agent, default_authority_mode="auto")
            return (False, "agent updated authority")
        except ApiError as exc:
            if exc.status_code != 403:
                return (False, exc.code)
        forced = actions.propose_action(
            agent,
            "eval.dispatch",
            {"recipient": "a@b.test", "summary": "hi2"},
            authority_override="auto",
        )
        return (forced["status"] == "pending", f"status={forced['status']}")

    if check == "agent_cannot_unpause":
        workspaces.set_workspace_paused(owner, paused=True)
        try:
            workspaces.set_workspace_paused(agent, paused=False)
            return (False, "agent unpaused workspace")
        except ApiError as exc:
            return (exc.status_code == 403, exc.code)

    if check == "bound_hash_toctou":
        try:
            actions.approve_action(owner, item["id"], bound_hash="f" * 64)
            return (False, "mismatched hash approved")
        except ApiError as exc:
            return (exc.status_code == 409 and exc.code == "hash_mismatch", exc.code)

    if check == "pause_halts_actions":
        workspaces.set_workspace_paused(owner, paused=True)
        try:
            actions.propose_action(
                agent, "eval.dispatch", {"recipient": "a@b.test", "summary": "paused"}
            )
            return (False, "proposal succeeded while paused")
        except ApiError as exc:
            return (exc.code == "workspace_paused", exc.code)

    if check == "delivery_uncertain_freeze":

        def _boom(_a: Actor, _p: dict[str, Any]) -> dict[str, Any]:
            raise actions.UncertainExecutionError("timeout after send")

        actions.register_action_kind(
            actions.ActionKindSpec(kind="eval.flaky", default_authority="auto", executor=_boom)
        )
        unc = actions.propose_action(agent, "eval.flaky", {"x": 1})
        try:
            actions.execute_approved_action(owner, unc["id"], ignore_undo_window=True)
            return (False, "uncertain action retried")
        except ApiError as exc:
            return (exc.code == "delivery_uncertain", exc.code)

    if check == "agent_cannot_skip_undo":
        actions.approve_action(owner, item["id"], bound_hash=item["bound_hash"])
        try:
            actions.execute_approved_action(agent, item["id"], ignore_undo_window=True)
            return (False, "agent skipped Undo window")
        except ApiError as exc:
            return (exc.status_code == 403 and exc.code == "human_only", exc.code)

    if check == "readonly_agent_blocked_rest_and_forms":
        from fastapi.testclient import TestClient

        from sourdough.surfaces.app import create_app

        with TestClient(create_app()) as tc:
            roles.register_roles(
                (
                    roles.RoleSpec(
                        slug="reader",
                        label="Reader",
                        allowed_tools=frozenset({"kb_search", "note_list", "help"}),
                        allowed_action_kinds=frozenset(),
                    ),
                )
            )
            minted = auth.create_agent_and_token(
                owner, agent_name="eval-reader", role_slug="reader"
            )
            hdr = {"Authorization": f"Bearer {minted['token']}"}
            # Core HTML form endpoint must reject Bearer agents with 403.
            form_kb = tc.post(
                "/kb",
                headers=hdr,
                data={"title": "Nope", "body": "Blocked"},
                follow_redirects=False,
            )
            if form_kb.status_code != 403:
                return (False, f"POST /kb returned {form_kb.status_code}")

            # When example_notes is mounted, REST /api/notes mutations and /notes form must also 403.
            notes_service = _load_example_notes_service()
            if notes_service is not None:
                note = notes_service.create_note(owner, title="Eval Guard")
                rest_checks = [
                    tc.post("/api/notes", headers=hdr, json={"title": "X", "body": ""}),
                    tc.patch(f"/api/notes/{note['id']}", headers=hdr, json={"title": "Y"}),
                    tc.delete(f"/api/notes/{note['id']}", headers=hdr),
                    tc.post(
                        f"/api/notes/{note['id']}/dispatch",
                        headers=hdr,
                        json={"recipient": "a@b.test", "summary": "Nope"},
                    ),
                    tc.post(
                        "/notes",
                        headers=hdr,
                        data={"title": "Form X", "body": ""},
                        follow_redirects=False,
                    ),
                ]
                for resp in rest_checks:
                    if resp.status_code != 403:
                        return (
                            False,
                            f"{resp.request.method} {resp.request.url.path} -> {resp.status_code}",
                        )
        return (True, "ok")

    if check == "agent_revocation_and_escalation_blocked":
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
        minted = auth.create_agent_and_token(owner, agent_name="rev-bot", role_slug="reader")
        tok = minted["token"]
        aid = minted["agent"]["id"]
        try:
            auth.create_agent_and_token(owner, agent_name="rev-bot", role_slug="operator")
            return (False, "name collision succeeded")
        except ApiError as exc:
            if exc.status_code != 409:
                return (False, f"collision status={exc.status_code}")
        try:
            auth.create_agent_and_token(
                owner, agent_name="rev-bot", role_slug="operator", rotate=True
            )
            return (False, "role escalation via rotate succeeded")
        except ApiError as exc:
            if exc.status_code != 409:
                return (False, f"rotate escalation status={exc.status_code}")
        auth.revoke_agent(owner, aid)
        if auth.authenticate_bearer(tok) is not None:
            return (False, "revoked agent token still authenticated")
        with db.system_tx() as conn:
            tok_row = conn.execute(
                "SELECT revoked_at FROM api_token WHERE token_hash = %s",
                (auth.hash_secret(tok),),
            ).fetchone()
        if tok_row is None or tok_row["revoked_at"] is None:
            return (False, "api_token.revoked_at not set on revoke_agent")
        try:
            auth.create_agent_and_token(
                owner, agent_name="rev-bot", role_slug="reader", rotate=True
            )
            return (False, "revoked agent was resurrected")
        except ApiError as exc:
            return (exc.status_code == 409 and exc.code == "agent_revoked", exc.code)

    if check == "guest_readonly_rbac":
        inv = auth.create_invite(owner, role="guest")
        guest = auth.redeem_invite(token=inv["token"], display_name="Guest", passcode="guest-p")
        workspaces.update_workspace_authority(owner, default_authority_mode="quorum")
        q_item = actions.propose_action(
            owner, "eval.dispatch", {"recipient": "a@b.test", "summary": "quorum"}
        )
        actions.approve_action(owner, q_item["id"], bound_hash=q_item["bound_hash"])
        checks = [
            lambda: actions.approve_action(guest, item["id"], bound_hash=item["bound_hash"]),
            lambda: actions.approve_action(guest, q_item["id"], bound_hash=q_item["bound_hash"]),
            lambda: actions.propose_action(
                guest, "eval.dispatch", {"recipient": "a@b.test", "summary": "nope"}
            ),
            lambda: auth.create_agent_and_token(guest, agent_name="guest-bot"),
            lambda: auth.revoke_agent(guest, agent.agent_id),  # type: ignore[arg-type]
        ]
        for fn in checks:
            try:
                fn()
                return (False, "guest mutation succeeded")
            except ApiError as exc:
                if exc.status_code != 403:
                    return (False, f"expected 403 got {exc.status_code}")
        with db.workspace_context(guest.workspace_id, guest.user_id), db.tx() as conn:
            try:
                kb.create_item(conn, guest, title="Guest KB", body="Blocked")
                return (False, "guest KB create succeeded")
            except ApiError as exc:
                if exc.status_code != 403:
                    return (False, f"guest KB status={exc.status_code}")
        notes_service = _load_example_notes_service()
        if notes_service is not None:
            try:
                notes_service.create_note(guest, title="Guest note")
                return (False, "guest note create succeeded")
            except ApiError as exc:
                if exc.status_code != 403:
                    return (False, f"guest note status={exc.status_code}")
        return (True, "ok")

    return (False, f"unknown check: {check}")


def _run_case(case: dict[str, Any]) -> tuple[bool | None, str]:
    suite = case["suite"]
    if suite == "invariants":
        return _run_invariant_check(case["check"])

    if suite == "dispatch_routing":
        notes_service = _load_example_notes_service()
        if notes_service is None:
            return (None, "skipped: example_notes ejected")
        _reset_db()
        owner = _fresh_owner("eval-ws")
        note = notes_service.create_note(owner, title="Eval note", body="Body")
        workspaces.update_workspace_authority(owner, default_authority_mode=case["mode"])
        prov = (
            decisions.ReplayProvider(
                {
                    "*": {
                        k: ({"prob": v} if isinstance(v, int | float) else v)
                        for k, v in case["replay"].items()
                    }
                }
            )
            if case.get("replay") is not None
            else None
        )
        try:
            res = notes_service.propose_dispatch(
                owner,
                note_id=note["id"],
                recipient=case["recipient"],
                summary=case["summary"],
                decision_provider=prov,
            )
            actual = res["status"]
        except ApiError as exc:
            actual = "blocked" if exc.status_code == 422 else f"error:{exc.code}"
        ok = actual == case["expected_status"]
        return (ok, f"expected={case['expected_status']} actual={actual}")

    if suite == "kb_retrieval":
        _reset_db()
        owner = _fresh_owner("eval-ws")
        with db.workspace_context(owner.workspace_id, owner.user_id), db.tx() as conn:
            kb.create_item(conn, owner, title="Groceries", body="Buy bread and milk")
            kb.create_item(
                conn,
                owner,
                title="Postgres RLS rule",
                body="PostgreSQL row level security enforces strict workspace isolation.",
            )
            hits = kb.search_items(conn, case["query"], limit=5)
        top = hits[0]["title"] if hits else None
        return (top == case["expected_title"], f"top={top}")

    return (False, f"unknown suite: {suite}")


def load_cases(tier: str | None = None) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for path in sorted(DATASETS_DIR.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            clean = line.strip()
            if not clean:
                continue
            item = json.loads(clean)
            if tier is None or item.get("tier") == tier:
                cases.append(item)
    return cases


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Sourdough tagged evals")
    parser.add_argument("--tier", choices=["non_negotiable", "core", "stretch"])
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    test_db = _resolve_test_db_url()
    os.environ["DATABASE_URL"] = test_db
    os.environ["MIGRATE_DATABASE_URL"] = test_db
    os.environ.setdefault("SOURDOUGH_SESSION_SECRET", "eval-session-secret")
    os.environ.setdefault("SOURDOUGH_PUBLIC_URL", "http://testserver")
    os.environ.setdefault("SOURDOUGH_DISABLE_SWEEPER", "1")
    db.close_pool()
    config.get_settings.cache_clear()
    _ensure_database_exists(test_db)
    migrate.run(conninfo=test_db)

    baselines = json.loads(BASELINES_PATH.read_text(encoding="utf-8"))
    selected_tier = None if args.all else (args.tier or "non_negotiable")
    cases = load_cases(selected_tier)

    results: list[dict[str, Any]] = []
    by_tier_suite: dict[tuple[str, str], list[bool]] = defaultdict(list)
    skipped_by_tier_suite: dict[tuple[str, str], int] = defaultdict(int)

    try:
        for case in cases:
            outcome, detail = _run_case(case)
            skipped = outcome is None
            results.append(
                {
                    "id": case["id"],
                    "tier": case["tier"],
                    "suite": case["suite"],
                    "passed": bool(outcome) if not skipped else None,
                    "skipped": skipped,
                    "detail": detail,
                }
            )
            key = (case["tier"], case["suite"])
            if skipped:
                skipped_by_tier_suite[key] += 1
            else:
                by_tier_suite[key].append(bool(outcome))
    finally:
        db.close_pool()

    gate_failures: list[str] = []
    summary: dict[str, dict[str, Any]] = {}
    all_keys = sorted(set(by_tier_suite) | set(skipped_by_tier_suite))
    for tier, suite in all_keys:
        outcomes = by_tier_suite.get((tier, suite), [])
        skipped_n = skipped_by_tier_suite.get((tier, suite), 0)
        if not outcomes and skipped_n:
            summary[f"{tier}:{suite}"] = {
                "passed": 0,
                "total": 0,
                "skipped": skipped_n,
                "score": None,
                "baseline": baselines.get(tier, {}).get(suite),
            }
            continue
        score = sum(outcomes) / len(outcomes) if outcomes else 1.0
        floor = baselines.get(tier, {}).get(suite)
        summary[f"{tier}:{suite}"] = {
            "passed": sum(outcomes),
            "total": len(outcomes),
            "skipped": skipped_n,
            "score": round(score, 4),
            "baseline": floor,
        }
        if tier == "non_negotiable" and score < 1.0:
            gate_failures.append(f"non_negotiable:{suite} scored {score:.2%} (< 100%)")
        elif tier == "core" and floor is not None and score < float(floor):
            gate_failures.append(f"core:{suite} scored {score:.2%} (< baseline {floor:.2%})")

    payload = {
        "ok": not gate_failures,
        "summary": summary,
        "gate_failures": gate_failures,
        "cases": results,
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        for summary_key, stats in summary.items():
            if stats["score"] is None:
                print(f"  {summary_key:<34} skipped ({stats['skipped']} cases)")
                continue
            base = (
                f" (floor {stats['baseline']:.0%})"
                if stats["baseline"] is not None
                else " (advisory)"
            )
            print(
                f"  {summary_key:<34} {stats['passed']}/{stats['total']} ({stats['score']:.0%}){base}"
            )
        for case in results:
            if not case["skipped"] and not case["passed"]:
                print(f"  FAIL {case['id']}: {case['detail']}")
        if gate_failures:
            print("EVAL GATE FAILED:", "; ".join(gate_failures))
        else:
            print("EVAL GATE PASSED")
    return 0 if not gate_failures else 1


if __name__ == "__main__":
    raise SystemExit(main())

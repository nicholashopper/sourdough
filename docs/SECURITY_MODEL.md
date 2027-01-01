# Sourdough Security Model

This document summarizes Sourdough's trust boundaries, invariants, and defense-in-depth controls. Every invariant listed here is verified continuously by `tests/lints/`, `tests/core/`, and the `non_negotiable` eval tier.

## 1. Multi-Tenant Isolation (Postgres 17 RLS)

Every tenant-scoped table (plus `workspace` and `user_account`) enables and forces Row-Level Security (`ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY`).

- **Role switching:** `core/db.py:tx()` executes `SET LOCAL ROLE sourdough_app` (`NOLOGIN NOBYPASSRLS`) on every transaction and sets transaction-local `app.workspace_id` and `app.user_id` via `set_config(..., true)`.
- **Fail-closed defaults:** When no workspace context is bound, `app_workspace_id()` returns `NULL`. Every tenant table reads zero rows and rejects every insert.
- **Composite foreign keys:** Every tenant table uses `PRIMARY KEY (workspace_id, id)` and composite `(workspace_id, fk_id)` foreign keys, making cross-workspace joins structurally impossible.
- **Private visibility:** `kb_item` enforces `visibility = 'workspace' OR owner_user_id = app_user_id()` directly in Postgres RLS, so private notes cannot leak even across members of the same workspace.
- **Automated lint:** `tests/lints/test_db_invariants.py` inspects `pg_class`, `pg_policy`, and `pg_constraint` against a live Postgres 17 instance and fails CI if any new table omits forced RLS, policies, grants, or composite FKs.

## 2. Narrow `system_tx()` Allowlist

Only audited infrastructure paths may bypass RLS via `db.system_tx()`:

- `src/sourdough/core/db.py` (definition)
- `src/sourdough/core/migrate.py` (schema migrations)
- `src/sourdough/core/auth.py` (login, workspace creation, invite redemption, token lookup, global `auth_rate_bucket`, and workspace-ID listing for the sweeper)
- `src/sourdough/core/oauth.py` (OAuth 2.1 client registration, code exchange, refresh rotation, and revocation)

`tests/lints/test_layers.py` enforces this allowlist at the AST level. Feature slices and domain modules can never call `system_tx()`.

## 3. Non-Negotiable Human-Only Authority Meta-Rule

Regardless of a workspace's authority dial (`auto`, `rule_escalated`, `approve`, or `quorum`):

- **Non-human actors (agents) and `guest` humans** can never approve, reject, undo, skip the Undo window (`ignore_undo_window=True`), settle `delivery_uncertain` items, lower authority modes, weaken decision thresholds, unpause a workspace, or mint/revoke agents.
- No `approve_action` tool exists on `/mcp`.
- HTML routes require a signed human session cookie; Bearer agent tokens are rejected on HTML form endpoints.
- REST feature routes enforce the same `roles.tool_allowed()` checks as `/mcp`, preventing a read-only agent from bypassing MCP role limits over REST.

## 4. Action Execution Integrity, TOCTOU & Crash Safety

- **Cryptographic hash binding (`bound_hash`):** `propose_action()` computes a canonical SHA-256 `bound_hash` over `(kind, canonical_payload)`. Approval requires the exact `bound_hash` (`409 hash_mismatch` if edited since review). Execution re-verifies `approved_hash == bound_hash` inside `SELECT ... FOR UPDATE`.
- **Policy generation (`policy_gen`):** Changing workspace authority or pausing bumps `workspace.policy_gen`. Pending or approved actions created under an older generation fail closed (`409 policy_changed`).
- **Correlation staleness (`correlation_keys`):** Inbound state changes call `actions.invalidate_by_correlation()` to mark overlapping pending/approved actions `stale` before execution.
- **No transactions across I/O:** `core/actions.py` and `core/action_exec.py` always close `db.tx()` before calling System-1 decision models or executing side effects.
- **Uncertain delivery freeze (`delivery_uncertain`):** If an executor raises `UncertainExecutionError` or a worker crashes and its 5-minute `claim_expires_at` lease expires, the sweeper moves the action to `status = 'uncertain', delivery_uncertain = true`. Sourdough **never auto-retries** an uncertain action; a human must verify remote state and settle it explicitly.

## 5. OAuth 2.1, CIMD SSRF Pinning & Credential Revocation

- **PKCE S256 required:** All authorization code exchanges require PKCE `S256` and exact `client_id` + `redirect_uri` validation.
- **SSRF-hardened CIMD (`core/cimd.py`):** HTTPS-only `client_id` URLs with a non-root path; rejects IP literals, `.localhost`/`.local`/`.internal`/`.lan`, userinfo, fragments, and dot-segments. Performs one DNS resolution, rejects if **any** returned IP is private, loopback, link-local (`169.254.0.0/16`), CGNAT (`100.64.0.0/10`), multicast, or reserved, and opens TLS directly to the vetted IP with SNI + hostname verification under a 3-second total wall-clock budget, zero redirects, and a 64 KB response cap.
- **Refresh-token family revocation:** Refresh tokens rotate on every use. Reusing a previously rotated token immediately revokes the entire `oauth_grant`, all refresh tokens, and all active `api_token` rows for that grant.
- **Agent revocation & anti-escalation:** Revoking an agent revokes all associated `api_token` rows. Minting a new agent rejects name collisions (`409`) instead of resurrecting a revoked agent or overwriting its role. When `ROLES` is configured, non-admins cannot mint roleless agents.

## 6. Web, CSRF, Rate Limits & Error Opacity

- **CSRF defense (`core/csrf.py`):** State-changing HTML POST routes verify both `Origin`/`Referer` and a signed CSRF token bound to the caller's session cookie.
- **Signed one-time flash cookies:** Banner messages use signed `HttpOnly` cookies rather than reflected query parameters.
- **Safe redirects:** Next-URL redirects validate same-origin relative paths before executing any action or error handler.
- **Postgres rate limiting:** Auth endpoints (`/login`, `/bootstrap`, `/join`, `/oauth/register`) enforce IP-keyed limits via `auth_rate_bucket`; `/mcp` enforces per-token limits via `rate_bucket`.
- **Opaque MCP errors:** Unexpected exceptions in `tools/call` log the full traceback server-side and return an opaque `internal_error` with a `request_id`, never raw exception text.

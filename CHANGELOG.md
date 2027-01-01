# Changelog

All core changes to Sourdough are recorded here so downstream forks can cherry-pick upgrades cleanly.

## [0.1.0] - 2027-01-01

### Added
- **License & OSS Hygiene**: Clean **MIT License**, Contributor Covenant `CODE_OF_CONDUCT.md`, `docs/DEPLOY.md`, `docs/SECURITY_MODEL.md`, `docs/UPGRADING.md`, runnable copy-paste SQL + Python recipes in `docs/patterns/`, and PEP 621 package metadata + `mypy` type checking in `pyproject.toml`.
- **Layer 1 (`core/`)**:
  - Postgres 17 forced RLS tenancy (`workspace`, `user_account`, and every tenant table), PgBouncer-safe `tx()`/`system_tx()`, and append-only `audit_log`.
  - Built-in OAuth 2.1 + PKCE S256 + SSRF-hardened CIMD (IP pinning) + DCR + rotating refresh tokens with reuse-family revocation + strict `client_id` validation + revocation cascade into `api_token`.
  - Dual-era stateless Streamable HTTP `POST /mcp` supporting both `2026-07-28` (`server/discover`, `MCP-Protocol-Version` / `_meta`, `-32022` unsupported version) and `2025-11-25` (`initialize` fallback), `202 Accepted` for JSON-RPC notifications, and opaque `internal_error` with `request_id`.
  - Configurable `ActionKindSpec` authority dial (`auto`, `rule_escalated`, `approve`, `quorum`), global Pause + `policy_gen` + `bound_hash` + `correlation_keys` staleness, human-only Undo window enforcement, `delivery_uncertain` freeze, approved-action sweeper, and expired `executing` crash-lease reaper (`core/action_exec.py`).
  - Real System-1 decision wire adapters (`core/decision_wire.py` + `core/decisions.py`) for Gemini Decisions, TypeSafe Jev, OpenAI-compatible / local Clef / custom HTTP, and deterministic `ReplayProvider` (default `none`).
  - Signed CSRF + `Origin`/`Referer` middleware (`core/csrf.py`), Postgres-backed auth rate limiting (`auth_rate_bucket`), guest read-only RBAC capabilities (`can_write`, `can_approve`, `can_manage_agents`), wildcard (`"*"`) `RoleSpec` support, agent un-revocation/collision blocking, and full-text `kb_item` with `workspace | private` RLS.
- **Layer 2 (`domain/`)**: Domain-neutral `RoleSpec` registry (`ROLES = ()` by default), decision question catalog, and policy helpers decoupled from `example_notes`.
- **Layer 3 (`features/example_notes/`)**: Minimal, 1-command ejectable (`sd eject-example`) vertical slice proving audited CRUD (`workspace_note`) and gated action dispatch (`note.dispatch`) with REST role parity.
- **Layer 4 (`surfaces/`)**:
  - Industrial Kitchen-Lab Jinja2 web UI (server-rendered HTML + minimal vanilla JS for live Undo countdowns; zero external JS frameworks), `/queue` review workbench, `/activity` Audit Log viewer + `audit_list` MCP tool, styled `/oauth/authorize` consent page, signed one-time `HttpOnly` flash cookies, `SOURDOUGH_DEMO_MODE` / `SOURDOUGH_ALLOW_SIGNUP` production gates, and `sd` CLI (`migrate`, `seed`, `serve`, `worker`, `eject-example`, `lint`, `test`, `eval`, `doctor`).
  - Industrial Kitchen-Lab brand asset pipeline (`scripts/cutout.py`, transparent RGBA hardware hero & icons, `assets/manifest.json`, GitHub social preview).
- **Verification**: Offline AST 4-layer import + 450-LOC lints, `mypy` + Ruff, Postgres RLS/FK invariant lints (including `workspace` and `user_account`), isolated `TEST_DATABASE_URL` (`sourdough_test`), 3-tier tagged evals (`non_negotiable`, `core`, `stretch`), and `skills/hillclimb/SKILL.md`.

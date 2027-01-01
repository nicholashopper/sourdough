# Security Policy

## Reporting a Vulnerability

Please do not open a public GitHub issue for security vulnerabilities.

Use GitHub **Private Vulnerability Reporting** under the **Security -> Advisories** tab on this repository to report issues confidentially. Include reproduction steps, affected files or endpoints, and impact.

You can expect an initial acknowledgment within 5 business days.

## Scope

Security-sensitive surfaces in Sourdough include:

- Postgres Row-Level Security policies and `system_tx()` boundaries (`src/sourdough/core/db.py`, `migrations/`)
- OAuth 2.1, PKCE S256, refresh-token family revocation, and CIMD SSRF IP pinning (`src/sourdough/core/oauth.py`, `src/sourdough/core/cimd.py`)
- Session cookies, CSRF protection, auth rate limiting, passcode hashing, and Bearer token verification (`src/sourdough/core/auth.py`, `src/sourdough/core/csrf.py`)
- Action approval hash binding (`bound_hash`), Undo window enforcement, crash-lease reaping, and the human-only approval meta-rule (`src/sourdough/core/actions.py`, `src/sourdough/core/action_exec.py`)

See [`docs/SECURITY_MODEL.md`](docs/SECURITY_MODEL.md) for the full threat model and [`docs/DEPLOY.md`](docs/DEPLOY.md) for production hardening.

## Deployment Reminders

- Replace `SOURDOUGH_SESSION_SECRET` with a random 32+ byte secret in production.
- Set `SOURDOUGH_COOKIE_SECURE=true`, `SOURDOUGH_DEMO_MODE=false`, and `SOURDOUGH_ALLOW_SIGNUP=false`.
- Split `MIGRATE_DATABASE_URL` (schema owner) from `DATABASE_URL` (runtime connection).
- Set `SOURDOUGH_DB_POOLER=true` when connecting through PgBouncer or Supabase transaction poolers.

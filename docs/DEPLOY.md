# Deploying Sourdough to Production

Sourdough runs as one stateless Python web process and one Postgres 17 database. It does not require Redis, Celery, or a server-side LLM loop.

## 1. Lock Down Auth and Demo Flags

Production defaults fail closed. Set both demo flags to `false` in every deployed environment:

```bash
SOURDOUGH_DEMO_MODE=false
SOURDOUGH_ALLOW_SIGNUP=false
SOURDOUGH_COOKIE_SECURE=true
SOURDOUGH_PUBLIC_URL=https://app.example.com
```

- `SOURDOUGH_DEMO_MODE=false` hides pre-filled demo credentials and the open signup card on `/login`.
- `SOURDOUGH_ALLOW_SIGNUP=false` blocks `POST /bootstrap` (`403`) so strangers cannot create new workspaces on your server.
- Create your initial workspace during provisioning with a one-off bootstrap or CLI script, then invite humans via single-use invite links from **Settings**.
- `SOURDOUGH_PUBLIC_URL` must match the exact HTTPS origin seen by browsers and MCP clients. OAuth 2.1 metadata discovery (`/.well-known/oauth-protected-resource`, `/.well-known/oauth-authorization-server`) and CSRF `Origin` checks derive their expected origin from this value.

## 2. Split Migration and Runtime Postgres Roles

Use two connection strings in production so the running web server never holds DDL privileges:

- `MIGRATE_DATABASE_URL`: Connects as the schema owner role. Run `sd migrate` with this URL during deploy steps.
- `DATABASE_URL`: Connects as a runtime login role (`sourdough_runtime`) that cannot alter tables.

Example role setup in Postgres 17:

```sql
CREATE ROLE sourdough_owner LOGIN PASSWORD 'replace-with-strong-owner-password';
CREATE ROLE sourdough_runtime LOGIN PASSWORD 'replace-with-strong-runtime-password' NOBYPASSRLS;
```

Run migrations with `MIGRATE_DATABASE_URL` (which creates the `NOLOGIN NOBYPASSRLS` role `sourdough_app` and grants table privileges to it), then grant `sourdough_app` membership to your runtime role:

```sql
GRANT sourdough_app TO sourdough_runtime;
```

At runtime:
- `db.tx()` executes `SET LOCAL ROLE sourdough_app` and binds transaction-local `app.workspace_id` and `app.user_id` under forced RLS.
- `db.system_tx()` runs as the connection login role strictly inside allowlisted core auth/OAuth paths (`core/auth.py`, `core/oauth.py`, `core/migrate.py`). If you grant `sourdough_runtime` scoped access only to the tables read by `system_tx()` (or use a dedicated `BYPASSRLS` auth login role without DDL rights), even a code bug cannot run `DROP TABLE` or `ALTER TABLE`.

## 3. PgBouncer and Supabase Transaction Poolers

Set `SOURDOUGH_DB_POOLER=true` whenever `DATABASE_URL` points at a transaction pooler (such as PgBouncer in transaction mode or Supabase port `6543`):

```bash
SOURDOUGH_DB_POOLER=true
SOURDOUGH_POOL_MIN=1
SOURDOUGH_POOL_MAX=8
SOURDOUGH_DB_LOCK_TIMEOUT=5s
SOURDOUGH_DB_STATEMENT_TIMEOUT=30s
```

What `SOURDOUGH_DB_POOLER=true` changes in `core/db.py`:
- Sets psycopg3 `prepare_threshold=None` to prevent prepared-statement collisions across pooled backends.
- Skips session-level `SET TIME ZONE` during connection setup and applies `TimeZone`, `lock_timeout`, `statement_timeout`, `app.workspace_id`, `app.user_id`, and `SET LOCAL ROLE sourdough_app` strictly transaction-locally.
- Always run `MIGRATE_DATABASE_URL` against a **direct/session** Postgres port (for example port `5432`), never a transaction pooler.

## 4. HTTPS and Reverse Proxies

Terminate TLS at your reverse proxy (Caddy, Nginx, Fly.io, Render, or Cloud Run) and forward standard proxy headers:

- Forward `Host` and `X-Forwarded-Proto: https`.
- Forward client IP headers (`X-Forwarded-For` or `X-Real-IP`) from your trusted proxy so `SOURDOUGH_AUTH_RATE_LIMIT` buckets callers accurately.
- Start Uvicorn with `--proxy-headers --forwarded-allow-ips='*'` (or restrict to your proxy CIDR).
- Verify `GET /healthz` returns `200 OK` for orchestrator health probes.

## 5. Secrets and Rotation

Generate a cryptographically random session secret of at least 32 bytes:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

- **Rotating `SOURDOUGH_SESSION_SECRET`**: Replacing this secret immediately invalidates active browser session cookies and open CSRF form tokens. Humans sign in again cleanly; OAuth 2.1 Bearer tokens and refresh tokens stored hashed in Postgres remain valid.
- **Rotating `DECISION_API_KEY`**: Update the environment variable and restart the app. No database migration is required.
- **Revoking agent credentials**: Revoke individual agents in **Settings** (which revokes the `agent_identity`, `oauth_grant`, refresh tokens, and all `api_token` rows immediately).

## 6. Approved-Action Sweeper and Multi-Replica Scaling

Sourdough uses a lightweight sweeper to execute approved actions once their Undo window closes and to reap expired `executing` crash leases into `delivery_uncertain`.

- **Single replica**: Leave `SOURDOUGH_DISABLE_SWEEPER=0`. The FastAPI lifespan starts the async sweeper automatically.
- **Multiple web replicas**: Set `SOURDOUGH_DISABLE_SWEEPER=1` on web pods and run one dedicated worker process (`uv run sd worker`) as a sidecar or background service. Postgres `FOR UPDATE SKIP LOCKED` claims also protect against duplicate execution if two workers overlap briefly.

## Production Launch Checklist

| Check | Expected Production Value |
|---|---|
| `SOURDOUGH_PUBLIC_URL` | Exact `https://` public origin |
| `SOURDOUGH_COOKIE_SECURE` | `true` |
| `SOURDOUGH_DEMO_MODE` | `false` |
| `SOURDOUGH_ALLOW_SIGNUP` | `false` |
| `SOURDOUGH_SESSION_SECRET` | Random 32+ byte secret (never the example default) |
| `MIGRATE_DATABASE_URL` | Direct session Postgres connection (port `5432`) |
| `SOURDOUGH_DB_POOLER` | `true` if `DATABASE_URL` uses a transaction pooler |
| `SOURDOUGH_AUTH_RATE_LIMIT` | Positive integer (default `30` req/min) |
| `SOURDOUGH_MCP_RATE_LIMIT` | Positive integer (default `120` req/min) |
| Health check | `GET /healthz` returns `200` |

<p align="center">
  <img src="assets/brand/hero-kitchen-lab.png" width="540" alt="Sourdough Industrial Kitchen-Lab console: golden scored sourdough boule beside a clear glass starter jar on an alabaster and brushed-steel bench with a safety-orange authority dial and toggle switch" />
</p>

<h1 align="center">Sourdough</h1>

<p align="center">
  <strong>Fork a living starter, feed it your domain, and share it with your humans and their BYO agents.</strong>
</p>

<p align="center">
  <a href="https://nicholashopper.github.io/sourdough/"><img src="https://img.shields.io/badge/live%20demo-try%20in%20browser-FF4D00.svg" alt="Live Interactive Demo" /></a>
  <a href="https://github.com/nicholashopper/sourdough/actions/workflows/ci.yml"><img src="https://github.com/nicholashopper/sourdough/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-141413.svg" alt="MIT License" /></a>
  <img src="https://img.shields.io/badge/python-3.12%2B-141413.svg" alt="Python 3.12+" />
  <img src="https://img.shields.io/badge/postgres-17%20RLS-141413.svg" alt="Postgres 17 RLS" />
</p>

<p align="center">
  <a href="https://nicholashopper.github.io/sourdough/"><strong>Launch the Interactive Live Demo (The Miller Family Kitchen) &rarr;</strong></a><br/>
  <sub>Zero install, simulated in your browser: a family of four using personal Muse agents, a scheduled meal planner, grocery and table runners, Quorum approvals, Undo countdowns, RLS Pantry notes, and a live Agent Event Log.</sub>
</p>

---

## Why Sourdough? (BYO-Agent Workspace vs. Server-Side LLM Loops)

Most AI app templates bolt a chat box onto a server-side agent loop. You pay per-token server bills, lock users into one model vendor, and spend months re-inventing multi-tenant isolation, OAuth, human approval queues, and audit logs.

Sourdough flips the architecture:

- **Your humans bring their own frontier agents** (Codex, Cursor, Gemini CLI / Antigravity, OpenCode, or any OAuth 2.1 MCP client). All reasoning, drafting, and tool planning runs inside the harness they already pay for.
- **Your server stays deterministic, cheap, and tiny (~3,500 LOC core).** Postgres 17 enforces Row-Level Security on every query. FastAPI serves a clean human web workbench plus a stateless `/mcp` endpoint. An optional System-1 decision model acts strictly as a read-side policy referee, never a generative loop.
- **It is a forkable starter, not a framework.** Clone the repo, run one command (`sd eject-example`) to remove the starter notes slice, and let your coding agent build vertical slices straight onto a legible, lint-guarded core.

> **One non-negotiable house rule:** Regardless of workspace settings, **non-human actors and read-only guests can never approve actions, skip the Undo window, weaken authority settings, or unpause a workspace.**

---

## Ingredients

| Component | Spec | Role in the Kitchen-Lab |
|---|---|---|
| **Postgres 17** | Forced RLS (`sourdough_app`), composite `(workspace_id, id)` FKs | Multi-actor tenancy for 1 human, a household, or a team |
| **Python 3.12 + FastAPI** | Plain SQL (`psycopg3`), Jinja2 HTML, zero JS frameworks | Server-rendered workbench, REST API, and stateless `/mcp` |
| **OAuth 2.1 + Dual-Era MCP** | PKCE S256, SSRF-pinned CIMD, DCR, `2026-07-28` & `2025-11-25` | Frictionless BYO agent sign-in and rotating token revocation |
| **Authority Dial & Sweeper** | `bound_hash`, Undo window, Pause switch, crash-lease reaper | Safe execution of external or irreversible actions |
| **Zero Server LLM Loops** | Optional System-1 referee (`DECISION_PROVIDER=none` by default) | Zero API keys required to boot, test, and ship |

---

## <img src="assets/brand/icon-starter.png" width="44" align="absmiddle" alt="" /> Step 1: Wake the Starter (60 Seconds, Zero API Keys)

```bash
docker compose up --build
```

Open `http://localhost:8000` and sign in to the seeded local demo workspace (`SOURDOUGH_DEMO_MODE=true` in Compose; `false` by default in production):

- **Workspace:** `demo`
- **Identity:** `demo@example.local`
- **Passcode:** `sourdough`

Docker Compose starts Postgres 17, runs SQL migrations, seeds two starter notes plus shared/private pantry items, prints a demo Bearer token in the `app` container logs, and boots both the web UI and stateless `/mcp`.

Verify `/mcp` with the demo token (or mint a fresh one in **Settings**):

```bash
curl -sS -X POST http://localhost:8000/mcp \
  -H "Authorization: Bearer <TOKEN>" \
  -H "Content-Type: application/json" \
  -H "MCP-Protocol-Version: 2026-07-28" \
  -d '{"jsonrpc":"2.0","id":1,"method":"server/discover","params":{}}'
```

---

## <img src="assets/brand/icon-slice.png" width="44" align="absmiddle" alt="" /> Step 2: Feed It Your Domain

Sourdough ships with one minimal starter slice (`example_notes`) proving direct audited CRUD (`workspace_note`) alongside a gated action (`note.dispatch`) across HTML, REST, and MCP.

When you are ready to build your real domain:

1. Click **Use this template** on GitHub (or fork the repo).
2. Remove the starter slice in one command:

```bash
uv run sd eject-example
```

3. Describe your domain, actors, and execution boundaries in [`docs/CONTEXT.md`](docs/CONTEXT.md).
4. Point your coding agent at [`AGENTS.md`](AGENTS.md) and [`docs/patterns/add-feature.md`](docs/patterns/add-feature.md) to build your first vertical slice.

### Four One-Way Layers (Enforced by AST Lints)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/layers-architecture-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/layers-architecture-light.png" />
    <img src="assets/brand/layers-architecture-light.png" width="100%" alt="Sourdough Four One-Way Layers schematic: Layer 4 surfaces/ (FastAPI, Jinja2 HTML workbench, stateless /mcp, sd CLI) flows strictly downward into Layer 3 isolated features/<slug>/ vertical slices (zero sibling imports), Layer 2 domain/ policy grammar, and Layer 1 core/ (Postgres 17 RLS, OAuth 2.1, MCP, actions, sweeper, decisions, KB, CSRF, capped at 450 LOC per file), with post-commit core/hooks.py events feeding back to isolated slices." />
  </picture>
</p>

Imports flow strictly downward. Sibling features never import each other; cross-feature reactions use post-commit events in `core/hooks.py`. Every module in `core/` is capped at 450 LOC so coding agents never lose the plot.

---

## <img src="assets/brand/icon-dial.png" width="44" align="absmiddle" alt="" /> Step 3: Set the Authority Dial & Safety Latch

Direct edits (`note_create`, `kb_create`) write immediately and record an `audit_log` entry. External or irreversible actions register an `ActionKindSpec` and flow through the workspace **Authority Dial**:

| Dial Setting | Behavior |
|---|---|
| **`auto`** | Executes immediately after deterministic policy checks pass. |
| **`rule_escalated`** *(default)* | Auto-runs clean proposals; escalates borderline proposals to `/queue` based on deterministic rules or an optional System-1 referee. |
| **`approve`** | Every proposal lands in `/queue` and waits for one human approval. |
| **`quorum`** | Requires 2+ distinct human approvals bound to the exact same `bound_hash`. |

Every governed action is protected by five mechanical latches:

1. **Cryptographic `bound_hash`:** Approvals sign the canonical SHA-256 hash of `(kind, payload)`. Any edit between review and approval fails closed with `409 hash_mismatch`.
2. **Undo window + live sweeper:** Approved actions wait for `undo_seconds` with a live countdown in `/queue` so accidental taps cancel cleanly. Once the window closes, the background sweeper (or standalone `sd worker`) claims and runs the executor outside any Postgres transaction.
3. **Global Pause switch & `policy_gen`:** Flipping **Pause** halts every new proposal, approval, and execution immediately and bumps `policy_gen` so pre-pause proposals cannot sneak through.
4. **Crash-safe `delivery_uncertain`:** If a remote call times out or a worker crashes mid-flight (`claim_expires_at` expires), the sweeper freezes the action as `uncertain`. Sourdough **never auto-retries** uncertain side effects. A human verifies remote state and resolves it explicitly.
5. **Optional System-1 referee (`core/decisions.py`):** Plug in **Gemini Decisions** (`gemini`), **TypeSafe Jev** (`jev`), **OpenAI Decisions** (`openai`), local **Clef** (`local_clef`), or any `custom_http` endpoint to score proposals outside the agent's context window. Defaults to `none` with explicit per-question `on_unavailable` (`skip` | `escalate` | `block`).

---

## <img src="assets/brand/icon-bake.png" width="44" align="absmiddle" alt="" /> Step 4: Bake Until 95% (Hillclimb Evals)

Sourdough ships a deterministic 3-tier eval harness (`uv run sd eval --all`) and a built-in coding-agent hillclimb loop (`src/sourdough/skills/hillclimb/SKILL.md`):

- **`non_negotiable` (100% hard gate):** Security and isolation invariants: RLS tenant separation, private KB isolation, human-only approvals, guest read-only boundaries, Undo window bypass blocks, and OAuth/agent revocation. Never weakened.
- **`core` (ratcheted in `evals/baselines.json`):** Starter scaffold covering policy routing and KB retrieval. As you feed Sourdough your own domain cases, ratchet your `core` floor upward toward **95%+** without overfitting.
- **`stretch` (advisory frontier):** Hard edge cases tracked without blocking CI until ready to promote into `core`.

```bash
uv run sd eval --all --json
```

---

## <img src="assets/brand/icon-share.png" width="44" align="absmiddle" alt="" /> Step 5: Slice & Share

Sourdough serves **dual-era stateless Streamable HTTP MCP** (`2026-07-28` `server/discover` + `2025-11-25` `initialize` fallback) alongside built-in **OAuth 2.1** (PKCE S256, SSRF-pinned CIMD, and DCR).

- **OAuth 2.1 clients:** Point your client at `https://your-host.example/mcp`. It discovers `/.well-known/oauth-protected-resource`, completes PKCE on the styled `/oauth/authorize` consent page, and receives rotating refresh tokens.
- **Bearer token clients:** Mint a scoped token in **Settings**, export `SOURDOUGH_MCP_TOKEN`, and paste one of the configs below.

<details>
<summary><strong>Codex</strong> (<code>~/.codex/config.toml</code>)</summary>

```toml
[mcp_servers.sourdough]
url = "http://localhost:8000/mcp"
bearer_token_env_var = "SOURDOUGH_MCP_TOKEN"
```

</details>

<details>
<summary><strong>Cursor</strong> (<code>.cursor/mcp.json</code>)</summary>

```json
{
  "mcpServers": {
    "sourdough": {
      "url": "http://localhost:8000/mcp",
      "headers": {
        "Authorization": "Bearer ${env:SOURDOUGH_MCP_TOKEN}"
      }
    }
  }
}
```

</details>

<details>
<summary><strong>Gemini CLI / Antigravity</strong> (<code>~/.gemini/settings.json</code>)</summary>

```json
{
  "mcpServers": {
    "sourdough": {
      "httpUrl": "http://localhost:8000/mcp",
      "headers": {
        "Authorization": "Bearer $SOURDOUGH_MCP_TOKEN"
      }
    }
  }
}
```

</details>

<details>
<summary><strong>OpenCode</strong> (<code>opencode.json</code>)</summary>

```json
{
  "mcp": {
    "sourdough": {
      "type": "remote",
      "url": "http://localhost:8000/mcp",
      "headers": {
        "Authorization": "Bearer {env:SOURDOUGH_MCP_TOKEN}"
      }
    }
  }
}
```

</details>

**Humans & Roles:** Invite partners, roommates, or teammates via one-time signed invite links (`admin`, `member`, or read-only `guest`) from **Settings**. Agent roles stay off by default (`ROLES = ()` in `src/sourdough/domain/roles.py`); declare `RoleSpec` entries with explicit or wildcard (`"*"`) tool/action allowlists only when you need scoped agents (see [`docs/patterns/add-roles.md`](docs/patterns/add-roles.md)).

---

## <img src="assets/brand/icon-kb.png" width="44" align="absmiddle" alt="" /> Pantry & Audit Trail

- **Knowledge Base (`/kb`):** Postgres full-text `tsvector` search with row-level `workspace | private` visibility. Agents draft unconfirmed facts; humans confirm them. Upgrade to hybrid vector search with [`docs/patterns/pgvector-search.md`](docs/patterns/pgvector-search.md).
- **Audit Log (`/activity` & `audit_list`):** Every direct mutation, policy evaluation, human approval, quorum vote, Undo cancellation, and sweeper event writes to an append-only `audit_log` inspectable in `/activity` and readable over MCP via `audit_list`.

---

## Inside the Kitchen-Lab

| Review Queue (`/queue`) | Authority Dial & Agents (`/settings`) |
|---|---|
| ![Sourdough Review Queue showing pending action, bound_hash, and Undo countdown](assets/screenshots/queue.png) | ![Sourdough Settings showing Authority Dial, Pause switch, and BYO agent tokens](assets/screenshots/settings.png) |

---

## What You Can Bake With This

1. **Household Ops Hub:** Shared grocery lists, contractor scheduling, and bill-pay proposals where either partner approves outgoing emails or payments with quorum on big transfers.
2. **Indie Founder CRM:** Agents draft follow-ups and triage inbound leads into your shared KB; every 1:1 outbound message waits in `/queue` behind a `bound_hash` and 10-second Undo latch.
3. **Personal Finance Triage:** Sync bank transactions via a short `sd sync` worker, categorize expenses in Postgres, and gate transfers or dispute drafts behind `approve`.
4. **Team Support Desk:** Agents inspect docs in `/kb` and draft customer replies; System-1 policy checks escalate billing or refund edge cases to human reviewers.
5. **Shared Research Vault:** Private per-researcher notes alongside a workspace-wide curated knowledge base, queried over MCP by every member's preferred coding or research agent.

---

## Local Development & CLI

Start Postgres 17 (`docker compose up -d db`), then run:

```bash
uv sync --extra dev
uv run sd migrate
uv run sd seed --if-empty
uv run sd serve --reload
```

Tests and evals default to an isolated `sourdough_test` database (`TEST_DATABASE_URL`) so your local `sourdough` dev database stays intact. Pure AST lints (`pytest tests/lints/test_layers.py`) run offline with zero Postgres connection.

| Command | Purpose |
|---|---|
| `docker compose up --build` | Boot Postgres 17 + migrations + demo seed + web & MCP server |
| `uv run sd eject-example` | Remove `example_notes` cleanly and rewire routes for your own domain |
| `uv run sd worker` | Run the standalone approved-action sweeper & crash-lease reaper |
| `uv run sd lint` | Run Ruff + mypy + AST 4-layer/450-LOC lints + Postgres RLS/FK invariants |
| `uv run pytest` | Run the full conformance suite against isolated `sourdough_test` |
| `uv run sd eval --all` | Run `non_negotiable`, `core`, and `stretch` eval gates |
| `uv run sd doctor` | Inspect Postgres connectivity, `sourdough_app` role, and applied migrations |

---

## Swapping Out the Kitchen-Lab Theme

The Industrial Kitchen-Lab artwork is intentionally isolated and effortless to remove when you fork Sourdough for your own brand:

- Delete `assets/brand/` and `src/sourdough/surfaces/static/brand/` (all templates degrade gracefully with zero broken images or layout shifts).
- Swap the CSS custom properties at the top of `src/sourdough/surfaces/templates/base.html`.
- Keep or replace `scripts/cutout.py` if you generate your own transparent studio illustrations.

---

## Documentation & Recipes

- **Production Deployment:** [`docs/DEPLOY.md`](docs/DEPLOY.md) (split Postgres roles, PgBouncer/Supabase poolers, HTTPS, secret rotation, multi-replica sweeper)
- **Security Model:** [`docs/SECURITY_MODEL.md`](docs/SECURITY_MODEL.md) (RLS isolation, `system_tx()` allowlist, CIMD SSRF pinning, TOCTOU & crash safety)
- **Upgrading Your Fork:** [`docs/UPGRADING.md`](docs/UPGRADING.md) (`BOILERPLATE_VERSION` & cherry-picking core improvements)
- **Copy-Paste Recipes:** [`docs/patterns/`](docs/patterns/) (`add-feature`, `add-roles`, `decision-gates`, `ordered-decks`, `channel-stops`, `pgvector-search`, `oidc-auth`, `external-sync`)
- **Contributing & Security:** [`CONTRIBUTING.md`](CONTRIBUTING.md) · [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md) · [`SECURITY.md`](SECURITY.md) · [`CHANGELOG.md`](CHANGELOG.md)

## License

Sourdough is open source under the [MIT License](LICENSE).

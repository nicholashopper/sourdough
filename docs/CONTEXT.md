# Domain Context

Replace this file right after you fork Sourdough. Keep it under one page so every coding agent understands your workspace in one read.

## Purpose

- **Starter state (current):** Minimal starter notes slice (`example_notes`) proving direct audited CRUD, shared/private KB search, gated actions (`note.dispatch`), OAuth 2.1 + `/mcp`, and the authority dial. Remove it in one command with `uv run sd eject-example` when ready to build your own domain.
- **Your fork (replace this line):** Describe what this workspace manages, who uses it (solo, household, or team), and which external channels or tools it connects to.

## Actors & Roles

- **Humans:** Workspace owners, admins, members, and read-only guests sign in via web passcode or one-time invite links.
- **BYO Agents:** External AI harnesses connect over `/mcp` via OAuth 2.1 (PKCE S256 + CIMD/DCR) or minted Bearer tokens.
- **Role mode:** Roleless by default (`ROLES = ()` in `src/sourdough/domain/roles.py`). Add `RoleSpec` entries only when you need per-agent tool subsets or authority floors.

## Execution Boundaries

- **Direct mutations (audited immediately):** Routine workspace edits (`note_create`, `note_update`, `kb_create`).
- **Gated actions (authority dial):** External or irreversible effects (`note.dispatch`).
- **Hard invariant:** Non-human actors and `guest` humans never approve actions, skip the Undo window, weaken authority settings, or unpause a workspace.

## Active Slices

| Slice | Tables | Action Kinds | MCP Tools |
|---|---|---|---|
| `features/example_notes/` | `workspace_note`, `note_dispatch` | `note.dispatch` | `note_list`, `note_create`, `note_update`, `note_propose_dispatch` |

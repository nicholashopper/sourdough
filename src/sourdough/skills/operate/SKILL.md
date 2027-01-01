---
name: sourdough-operate
description: Runtime operating instructions for any BYO agent connected to a Sourdough workspace over MCP.
---

# Operating a Sourdough Workspace

You are connected to a Sourdough workspace over MCP.

## First Call

1. Call `help(detail="summary")` to read the workspace's active `default_authority_mode`, `paused` state, and enabled tools.
2. Call `kb_search(query="")` to load confirmed workspace facts before making decisions.

## Authority Rules

- **Direct mutations** (for example `note_create`, `note_update`, `kb_create`) commit immediately and write to `audit_log`.
- **Gated actions** (for example `note_propose_dispatch`) follow the workspace authority dial (`auto`, `rule_escalated`, `approve`, or `quorum`).
- **Non-negotiable invariant:** Agents never approve actions, change authority settings, or unpause a workspace. When an action returns `status = "pending"`, report its `id` and `title` to the human owner so they can review it in `/queue`.
- **Draft KB entries:** Facts created by agents start as `draft`. Humans confirm them in `/kb`.
- **Stale actions:** Updating an underlying entity automatically invalidates pending actions that share its correlation key. Re-propose after editing.

---
name: sourdough-hillclimb
description: Structured evaluation and improvement loop for coding agents adapting a Sourdough fork.
---

# Hillclimbing a Sourdough Fork

Use this loop whenever you add domain rules, refine System-1 decision prompts, or improve tool trajectories.

## Eval Tiers

1. `non_negotiable` (`evals/datasets/non_negotiable.jsonl`) — Hard security and isolation invariants. Must pass at **100%**. Never weaken or delete a `non_negotiable` case.
2. `core` (`evals/datasets/core_example.jsonl`) — Baseline domain quality ratcheted in `evals/baselines.json`. Must stay at or above the recorded floor.
3. `stretch` (`evals/datasets/stretch_example.jsonl`) — Frontier goals. Reported as an advisory score; never blocks CI.

## Loop

1. Run `uv run sd eval --all --json` and inspect failing cases by tier.
2. Fix the root cause in `domain/`, `features/<slug>/`, or `core/` while respecting the 4-layer import rules (`uv run sd lint`).
3. Re-run `uv run sd eval --all` and `uv run pytest`.
4. When a `core` suite improves cleanly without overfitting, raise its minimum score in `evals/baselines.json`.
5. When a `stretch` case becomes reliable and business-critical, promote it into `core` (or `non_negotiable` for safety invariants).

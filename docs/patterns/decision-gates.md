# Pattern: Add a System-1 Decision Gate

Use a System-1 decision model to score outgoing actions or inbound payloads outside the agent's context window without holding a database transaction open.

## Steps

1. **Declare typed questions** in `src/sourdough/domain/decisions.py`:
   - `BoolQuestion(key, prompt, on_unavailable)` for binary safety or policy checks (`noul`).
   - `ChoiceQuestion(key, prompt, options, on_unavailable)` for mutually exclusive routing (`choice`).
   - `ScoreQuestion(key, prompt, levels, on_unavailable)` for ordinal priority or severity (`score`).
   - Set `on_unavailable="escalate"` (or `"block"`) on safety checks so outages never silently auto-execute.
2. **Write a deterministic router** in `src/sourdough/domain/policy.py` mapping `Mapping[str, DecisionResult]` to `PolicyVerdict("allow" | "escalate" | "block", reason, code)`.
3. **Attach both to `ActionKindSpec`** (`decision_input`, `decision_questions`, `decision_router`). `core/actions.py` closes the DB transaction before calling `evaluate_with_cache()`, caches results in `decision_cache`, and persists `decision_trace` on `action_item` and `audit_log`.
4. **Configure a provider** via environment variables and `/settings`:
   - `DECISION_PROVIDER=gemini` (Gemini Decisions API via `x-goog-api-key`)
   - `DECISION_PROVIDER=jev` (TypeSafe Jev System-1 API via `Bearer`)
   - `DECISION_PROVIDER=openai`, `local_clef`, or `custom_http` (generic JSON decision endpoint)
   - `DECISION_PROVIDER=none` (default: deterministic rules only, zero external keys)
5. **Test deterministically** with `ReplayProvider` in unit tests and `evals/datasets/core_*.jsonl`.

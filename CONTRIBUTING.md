# Contributing to Sourdough

Sourdough is an MIT-licensed, forkable starter repository. Contributions should keep the core small, legible, and free of domain-specific assumptions.

## Local Setup

Start Postgres 17 and install development dependencies:

```bash
docker compose up -d db
uv sync --extra dev
uv run sd migrate
```

Tests and evals default to a dedicated `sourdough_test` database (`TEST_DATABASE_URL`) so your local `sourdough` development database stays untouched.

Run the full check suite before opening a pull request:

```bash
uv run sd lint
uv run pytest
uv run sd eval --all
```

## Guidelines

- Keep `src/sourdough/core/` domain-neutral and within the 450-LOC per-module cap.
- Respect the four one-way architectural layers (`surfaces/` -> `features/` -> `domain/` -> `core/`).
- Do not add framework magic, DI containers, or server-side generative LLM loops.
- Add or update conformance tests in `tests/` for every behavioral change.
- Never weaken or delete an existing `non_negotiable` eval case in `evals/datasets/non_negotiable.jsonl`.
- Follow the [Code of Conduct](CODE_OF_CONDUCT.md).
- Write concise commit messages and focused pull requests.

## License

By contributing to this repository, you agree that your contributions are licensed under the [MIT License](LICENSE).

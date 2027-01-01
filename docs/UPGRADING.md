# Upgrading a Sourdough Fork

Sourdough is a flat starter repository, not a locked runtime dependency. You own every line in your fork, and `BOILERPLATE_VERSION` tracks which core release you started from.

## How Versioning Works

- `BOILERPLATE_VERSION` stores the semantic version of Sourdough's `core/` substrate (for example `0.1.0`).
- `CHANGELOG.md` lists every core fix, migration, and security patch by version.
- Because the four architectural layers keep `src/sourdough/core/` free of domain imports (`features/` and `domain/` never leak downward), upstream fixes in `core/` and `migrations/000*.sql` usually apply cleanly even after heavy customization.

## Recommended Upgrade Workflow

Add the upstream repository as a read-only remote once:

```bash
git remote add upstream https://github.com/nicholashopper/sourdough.git
git fetch upstream --tags
```

Inspect what changed since your current `BOILERPLATE_VERSION`:

```bash
cat BOILERPLATE_VERSION
git log --oneline v0.1.0..upstream/main -- src/sourdough/core/ migrations/ CHANGELOG.md
```

Choose the cleanest path for your fork:

### Option A: Cherry-Pick Specific Core Fixes (Recommended)

Cherry-pick individual security or substrate commits onto a branch:

```bash
git checkout -b upgrade/sourdough-core
git cherry-pick <commit-sha>
```

### Option B: Diff `src/sourdough/core/` Directly

When you want to pull a whole minor release of `core/` without touching your `domain/`, `features/`, or custom templates:

```bash
git diff v0.1.0..v0.2.0 -- src/sourdough/core/ > core-upgrade.patch
git apply --3way core-upgrade.patch
```

## Handling Migrations

- Core migrations live in the `0001` to `0099` range.
- Put all domain migrations in `0100+` (`0110_...`, `0120_...`) so numbers never collide.
- Never edit an already-applied migration file in place on a production database. If an upstream core change modifies an initial migration (`0001` to `0004`) for fresh installs, create a forward-only additive migration in your fork (for example `0095_add_auth_rate_bucket.sql`) to alter existing production tables safely.

## Verify After Upgrading

Update `BOILERPLATE_VERSION` when your fork matches the new baseline, then run the full verification suite:

```bash
uv run sd migrate
uv run sd lint
uv run pytest
uv run sd eval --all
```

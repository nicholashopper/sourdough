"""`sd` CLI: migrate, seed, serve, worker, eject-example, lint, test, eval, and doctor."""

from __future__ import annotations

import argparse
import importlib
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import uvicorn

from sourdough.core import action_exec, auth, db, kb, migrate
from sourdough.core.actor import Actor
from sourdough.core.config import get_settings

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent


def _resolve_project_root(override: str | None = None) -> Path:
    if override:
        return Path(override).resolve()
    cwd = Path.cwd().resolve()
    if (cwd / "pyproject.toml").is_file() and (cwd / "src" / "sourdough").is_dir():
        return cwd
    return REPO_ROOT


def _cmd_migrate(_args: argparse.Namespace) -> int:
    applied = migrate.run()
    if applied:
        print(f"Applied {len(applied)} migration(s): {', '.join(applied)}")
    else:
        print("Database schema is up to date.")
    return 0


def _cmd_seed(args: argparse.Namespace) -> int:
    with db.open_pool().connection() as conn:
        row = conn.execute("SELECT COUNT(*) AS n FROM workspace").fetchone()
        existing = int(row["n"]) if row else 0
    if args.if_empty and existing > 0:
        print("Workspace already seeded; skipping.")
        return 0
    if existing > 0:
        print("Workspace already exists; use a clean database to re-seed demo data.")
        return 0

    created = auth.create_workspace_with_owner(
        slug="demo",
        name="Demo Kitchen Lab",
        owner_name="Demo Owner",
        passcode="sourdough",
        email="demo@example.local",
    )
    owner = Actor.human(
        workspace_id=created["workspace"]["id"],
        user_id=created["user"]["id"],
        name=created["user"]["display_name"],
        member_role="owner",
    )

    try:
        notes_service = importlib.import_module("sourdough.features.example_notes.service")
    except ModuleNotFoundError as exc:
        if exc.name and exc.name.startswith("sourdough.features.example_notes"):
            notes_service = None
        else:
            raise

    if notes_service is not None:
        notes_service.create_note(
            owner,
            title="Starter is awake",
            body=(
                "Your workspace bench is live. Notes commit directly to Postgres with an audit "
                "entry; dispatches (note.dispatch) route through the workspace authority dial."
            ),
            tags=["starter", "recipe"],
            pinned=True,
        )
        notes_service.create_note(
            owner,
            title="Turn the authority dial",
            body=(
                "Open Settings to switch between auto, rule_escalated, approve, and quorum, "
                "inspect the Audit Log on /activity, or mint a Bearer token for /mcp. "
                "Run sd eject-example whenever you are ready to swap in your own domain."
            ),
            tags=["dial", "mcp"],
        )

    with db.workspace_context(owner.workspace_id, owner.user_id), db.tx() as conn:
        kb.create_item(
            conn,
            owner,
            title="Kitchen-Lab substrate overview",
            body=(
                "Sourdough runs Postgres 17 with forced Row-Level Security, OAuth 2.1, "
                "stateless MCP, cryptographic bound_hash approvals, and an Undo sweeper."
            ),
            kind="fact",
            visibility="workspace",
            tags=["architecture"],
        )
        kb.create_item(
            conn,
            owner,
            title="Private baker's note",
            body="Only the owner can read this jar; Postgres RLS hides it from every other member.",
            kind="note",
            visibility="private",
            tags=["privacy"],
        )

    minted = auth.create_agent_and_token(owner, agent_name="demo-agent")
    public_url = get_settings().public_url
    print("Seeded demo workspace:")
    print(f"  Web UI:    {public_url}/login")
    print("  Workspace: demo")
    print("  Identity:  demo@example.local (or 'Demo Owner')")
    print("  Passcode:  sourdough")
    print(f"  MCP URL:   {public_url}/mcp")
    print(f"  Demo Token ({minted['agent']['name']}): {minted['token']}")
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    uvicorn.run(
        "sourdough.surfaces.app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
    )
    return 0


def _cmd_worker(args: argparse.Namespace) -> int:
    from sourdough.surfaces import app as app_mod

    app_mod.register_all()
    interval = max(0.25, float(args.interval))
    if args.once:
        totals = action_exec.sweep_all_workspaces(auth.list_workspace_ids())
        print(json.dumps(totals))
        return 0

    print(f"Sourdough action sweeper running (interval={interval:.2f}s). Press Ctrl+C to stop.")
    try:
        while True:
            totals = action_exec.sweep_all_workspaces(auth.list_workspace_ids())
            if totals["reaped"] or totals["executed"]:
                print(
                    f"Sweep: workspaces={totals['workspaces']} reaped={totals['reaped']} "
                    f"completed={totals['completed']} failed={totals['failed']} "
                    f"uncertain={totals['uncertain']}",
                    flush=True,
                )
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\nSweeper stopped.")
        return 0


def _strip_marked_block(text: str, start_marker: str, end_marker: str, replacement: str = "") -> str:
    pattern = re.compile(
        rf"^[ \t]*{re.escape(start_marker)}.*?^[ \t]*{re.escape(end_marker)}[ \t]*\n?",
        re.MULTILINE | re.DOTALL,
    )
    return pattern.sub(replacement, text)


def _cmd_eject_example(args: argparse.Namespace) -> int:
    root = _resolve_project_root(args.root)
    dry_run = bool(args.dry_run)
    removed: list[str] = []
    updated: list[str] = []

    dir_targets = [
        root / "src" / "sourdough" / "features" / "example_notes",
    ]
    file_targets = [
        root / "migrations" / "0100_example_notes.sql",
        root / "tests" / "features" / "test_example_notes.py",
        root / "src" / "sourdough" / "surfaces" / "templates" / "notes.html",
    ]

    for target_dir in dir_targets:
        if target_dir.exists():
            removed.append(str(target_dir.relative_to(root)) + "/")
            if not dry_run:
                shutil.rmtree(target_dir)

    for target_file in file_targets:
        if target_file.exists():
            removed.append(str(target_file.relative_to(root)))
            if not dry_run:
                target_file.unlink()

    app_py = root / "src" / "sourdough" / "surfaces" / "app.py"
    if app_py.is_file():
        original = app_py.read_text(encoding="utf-8")
        rewritten = _strip_marked_block(
            original,
            "# --- example_notes:begin ---",
            "# --- example_notes:end ---",
            'EXAMPLE_NOTES_MOUNTED = False\nHOME_PATH = "/queue"\n',
        )
        rewritten = _strip_marked_block(
            rewritten,
            "# --- example_notes:register:begin ---",
            "# --- example_notes:register:end ---",
        )
        rewritten = _strip_marked_block(
            rewritten,
            "# --- example_notes:router:begin ---",
            "# --- example_notes:router:end ---",
        )
        if rewritten != original:
            updated.append(str(app_py.relative_to(root)))
            if not dry_run:
                app_py.write_text(rewritten, encoding="utf-8")

    base_html = root / "src" / "sourdough" / "surfaces" / "templates" / "base.html"
    if base_html.is_file():
        original_html = base_html.read_text(encoding="utf-8")
        rewritten_html = _strip_marked_block(
            original_html,
            "<!-- example_notes:nav:start -->",
            "<!-- example_notes:nav:end -->",
        )
        if rewritten_html != original_html:
            updated.append(str(base_html.relative_to(root)))
            if not dry_run:
                base_html.write_text(rewritten_html, encoding="utf-8")

    if not removed and not updated:
        print("Example slice already ejected.")
        return 0

    verb = "Would remove" if dry_run else "Removed"
    verb_upd = "Would update" if dry_run else "Updated"
    print("Ejected `example_notes` starter slice:" if not dry_run else "Dry run (`sd eject-example`):")
    for item in removed:
        print(f"  {verb}: {item}")
    for item in updated:
        print(f"  {verb_upd}: {item}")
    print("Next steps:")
    print("  1. Add your first feature slice under src/sourdough/features/<slug>/ (see docs/patterns/add-feature.md)")
    print("  2. Run `uv run sd lint` and `uv run pytest` to verify your clean base")
    return 0


def _cmd_lint(_args: argparse.Namespace) -> int:
    root = _resolve_project_root()
    r1 = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "src", "tests", "evals"], cwd=root
    )
    r2 = subprocess.run([sys.executable, "-m", "mypy", "src/sourdough"], cwd=root)
    r3 = subprocess.run([sys.executable, "-m", "pytest", "tests/lints"], cwd=root)
    return 0 if (r1.returncode == 0 and r2.returncode == 0 and r3.returncode == 0) else 1


def _cmd_test(args: argparse.Namespace) -> int:
    cmd = [sys.executable, "-m", "pytest", *args.pytest_args]
    return subprocess.run(cmd, cwd=_resolve_project_root()).returncode


def _cmd_eval(args: argparse.Namespace) -> int:
    cmd = [sys.executable, "-m", "evals.runner"]
    if args.all:
        cmd.append("--all")
    if args.tier:
        cmd.extend(["--tier", args.tier])
    if args.json:
        cmd.append("--json")
    return subprocess.run(cmd, cwd=_resolve_project_root()).returncode


def _cmd_doctor(_args: argparse.Namespace) -> int:
    s = get_settings()
    print(f"Public URL:        {s.public_url}")
    print(f"Decision provider: {s.decision_provider}")
    print(f"Demo mode:         {s.demo_mode} (allow_signup={s.allow_signup})")
    with db.open_pool().connection() as conn:
        ver = conn.execute("SELECT version() AS v").fetchone()
        role = conn.execute(
            "SELECT rolname, rolbypassrls FROM pg_roles WHERE rolname = 'sourdough_app'"
        ).fetchone()
        reg = conn.execute(
            "SELECT to_regclass('public.schema_migrations') AS tbl"
        ).fetchone()
        has_migs_table = bool(reg and reg["tbl"])
        mig_count: int | None = None
        if has_migs_table:
            migs = conn.execute("SELECT COUNT(*) AS n FROM schema_migrations").fetchone()
            mig_count = int(migs["n"]) if migs else 0
    print(f"Postgres:          {ver['v'].split(',')[0] if ver else 'unknown'}")
    print(f"App role:          {dict(role) if role else 'MISSING (run sd migrate)'}")
    if mig_count is None:
        print("Migrations:        MISSING (run sd migrate)")
    else:
        print(f"Migrations:        {mig_count} applied")
    ok = bool(role and not role["rolbypassrls"] and mig_count is not None)
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sd", description="Sourdough CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("migrate", help="Apply pending SQL migrations").set_defaults(func=_cmd_migrate)

    p_seed = sub.add_parser("seed", help="Seed the demo Kitchen-Lab workspace")
    p_seed.add_argument("--if-empty", action="store_true", help="Skip when any workspace exists")
    p_seed.set_defaults(func=_cmd_seed)

    p_serve = sub.add_parser("serve", help="Run the FastAPI web and MCP server")
    p_serve.add_argument("--host", default="0.0.0.0")
    p_serve.add_argument("--port", type=int, default=8000)
    p_serve.add_argument("--reload", action="store_true")
    p_serve.set_defaults(func=_cmd_serve)

    p_worker = sub.add_parser(
        "worker", help="Run the approved-action sweeper and crash lease reaper"
    )
    p_worker.add_argument(
        "--interval", type=float, default=2.0, help="Seconds between sweep passes (default: 2.0)"
    )
    p_worker.add_argument(
        "--once", action="store_true", help="Run a single sweep pass and print JSON totals"
    )
    p_worker.set_defaults(func=_cmd_worker)

    p_eject = sub.add_parser(
        "eject-example",
        help="Remove the starter example_notes slice and rewire app.py + base.html to /queue",
    )
    p_eject.add_argument(
        "--dry-run", action="store_true", help="Show planned changes without deleting files"
    )
    p_eject.add_argument(
        "--root", default=None, help="Optional project root directory (defaults to CWD)"
    )
    p_eject.set_defaults(func=_cmd_eject_example)

    sub.add_parser("lint", help="Run Ruff, mypy, and architecture/DB invariant lints").set_defaults(
        func=_cmd_lint
    )

    p_test = sub.add_parser("test", help="Run pytest conformance suite")
    p_test.add_argument("pytest_args", nargs="*")
    p_test.set_defaults(func=_cmd_test)

    p_eval = sub.add_parser("eval", help="Run tagged evaluation suite")
    p_eval.add_argument("--tier", choices=["non_negotiable", "core", "stretch"])
    p_eval.add_argument("--all", action="store_true")
    p_eval.add_argument("--json", action="store_true")
    p_eval.set_defaults(func=_cmd_eval)

    sub.add_parser("doctor", help="Check Postgres, RLS role, migrations, and config").set_defaults(
        func=_cmd_doctor
    )

    parsed = parser.parse_args(argv)
    try:
        return int(parsed.func(parsed))
    finally:
        db.close_pool()


if __name__ == "__main__":
    raise SystemExit(main())

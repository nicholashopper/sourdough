"""Pytest fixtures backed by an isolated Postgres 17 test DB with fast dynamic resets.

IMPORTANT: DB fixtures here are intentionally NOT `autouse=True` so pure AST lints
(`tests/lints/test_layers.py`) run offline with zero Postgres connection.
DB-backed suites (`tests/core/`, `tests/features/`) opt in via local `conftest.py`,
and DB invariant lints request `db_migrated` explicitly.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import Iterator
from typing import TYPE_CHECKING
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from psycopg import sql

from sourdough.core import actions, auth, config, db, hooks, mcp, migrate, roles
from sourdough.core.actor import Actor

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

DEFAULT_TEST_DB = "postgresql://sourdough:sourdough@localhost:5432/sourdough_test"


def resolve_test_db_url() -> str:
    """Return isolated test DB DSN, defaulting to `sourdough_test` (never dev `sourdough`)."""
    return os.environ.get("TEST_DATABASE_URL") or DEFAULT_TEST_DB


def ensure_database_exists(dsn: str) -> None:
    """Connect to `dsn`, auto-creating the target database via `postgres` if missing."""
    try:
        with psycopg.connect(dsn, connect_timeout=5):
            return
    except psycopg.OperationalError as orig_exc:
        if "does not exist" not in str(orig_exc).lower():
            raise
        parsed = urlsplit(dsn)
        db_name = parsed.path.lstrip("/")
        if not db_name or db_name == "postgres":
            raise
        maint_dsn = urlunsplit(parsed._replace(path="/postgres"))
        try:
            with psycopg.connect(maint_dsn, autocommit=True, connect_timeout=5) as conn:
                exists = conn.execute(
                    "SELECT 1 FROM pg_database WHERE datname = %s", (db_name,)
                ).fetchone()
                if exists is None:
                    with contextlib.suppress(psycopg.errors.DuplicateDatabase):
                        conn.execute(
                            sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_name))
                        )
        except psycopg.Error:
            raise orig_exc from None


def truncate_all_tables() -> None:
    """Dynamically truncate every non-migration table in the active Postgres schema."""
    with db.open_pool().connection() as conn, conn.transaction():
        rows = conn.execute(
            """SELECT tablename
               FROM pg_tables
               WHERE schemaname = current_schema()
                 AND tablename <> 'schema_migrations'
               ORDER BY tablename"""
        ).fetchall()
        names = [str(r["tablename"]) for r in rows]
        if names:
            stmt = sql.SQL("TRUNCATE TABLE {} RESTART IDENTITY CASCADE").format(
                sql.SQL(", ").join(sql.Identifier(name) for name in names)
            )
            conn.execute(stmt)


@pytest.fixture(scope="session")
def db_migrated() -> Iterator[None]:
    """Ensure the isolated test DB exists, migrate it once per session, and close pool at exit."""
    test_db = resolve_test_db_url()
    os.environ["DATABASE_URL"] = test_db
    os.environ["MIGRATE_DATABASE_URL"] = test_db
    os.environ.setdefault("SOURDOUGH_SESSION_SECRET", "test-session-secret-not-for-prod")
    os.environ.setdefault("SOURDOUGH_PUBLIC_URL", "http://testserver")
    os.environ.setdefault("SOURDOUGH_DISABLE_SWEEPER", "1")
    db.close_pool()
    config.get_settings.cache_clear()
    ensure_database_exists(test_db)
    migrate.run(conninfo=test_db)
    yield
    db.close_pool()


@pytest.fixture
def clean_db(db_migrated: None) -> Iterator[None]:
    """Reset in-memory registries and dynamically truncate all tables before each DB test."""
    from sourdough.surfaces.app import register_all

    config.get_settings.cache_clear()
    actions.clear_action_kinds()
    mcp.clear_tools()
    hooks.clear_handlers()
    roles.register_roles(())
    register_all()
    truncate_all_tables()
    yield
    hooks.clear_handlers()
    roles.register_roles(())


@pytest.fixture
def client(clean_db: None) -> Iterator[TestClient]:
    from fastapi.testclient import TestClient

    from sourdough.surfaces.app import create_app

    app = create_app()
    with TestClient(app) as tc:
        yield tc


@pytest.fixture
def workspace_owner(clean_db: None) -> tuple[dict, Actor]:
    created = auth.create_workspace_with_owner(
        slug="alpha",
        name="Alpha Workspace",
        owner_name="Alice",
        passcode="pass-alpha",
        email="alice@example.test",
    )
    actor = Actor.human(
        workspace_id=created["workspace"]["id"],
        user_id=created["user"]["id"],
        name=created["user"]["display_name"],
        member_role="owner",
    )
    return created["workspace"], actor

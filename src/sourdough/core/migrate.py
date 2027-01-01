"""Advisory-locked, idempotent SQL migration runner."""

from __future__ import annotations

from pathlib import Path

import psycopg

from sourdough.core.config import get_settings


def _pending(conn: psycopg.Connection, migrations_dir: Path) -> list[Path]:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS schema_migrations (
               filename text PRIMARY KEY,
               applied_at timestamptz NOT NULL DEFAULT now()
           )"""
    )
    done = {row[0] for row in conn.execute("SELECT filename FROM schema_migrations").fetchall()}
    return [p for p in sorted(migrations_dir.glob("*.sql")) if p.name not in done]


def run(conninfo: str | None = None, migrations_dir: Path | None = None) -> list[str]:
    """Apply all pending `migrations/*.sql` in filename order. Returns applied filenames."""
    s = get_settings()
    directory = migrations_dir or s.migrations_dir
    target = conninfo or s.migrate_database_url or s.database_url
    applied: list[str] = []
    with psycopg.connect(target, autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(hashtext('sourdough.migrate'))")
        try:
            for path in _pending(conn, directory):
                sql_text = path.read_text(encoding="utf-8")
                with conn.transaction():
                    conn.execute(sql_text)  # type: ignore[arg-type]
                    conn.execute(
                        "INSERT INTO schema_migrations (filename) VALUES (%s)",
                        (path.name,),
                    )
                applied.append(path.name)
        finally:
            conn.execute("SELECT pg_advisory_unlock(hashtext('sourdough.migrate'))")
    return applied

"""Database and security invariant lints: `system_tx()` allowlist, RLS coverage, composite FKs."""

from __future__ import annotations

import ast
from pathlib import Path

from sourdough.core import db

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SRC_ROOT = REPO_ROOT / "src" / "sourdough"

ALLOWED_SYSTEM_TX_FILES = frozenset(
    {
        "core/db.py",
        "core/migrate.py",
        "core/auth.py",
        "core/oauth.py",
    }
)

NO_RLS_TABLES = frozenset(
    {
        "schema_migrations",
        "oauth_client",
        "api_token",
        "auth_rate_bucket",
    }
)

NON_TENANT_FK_TABLES = frozenset(
    {
        "schema_migrations",
        "workspace",
        "user_account",
        "oauth_client",
        "api_token",
        "auth_rate_bucket",
    }
)


def test_system_tx_allowlist() -> None:
    violations: list[str] = []
    for path in sorted(SRC_ROOT.rglob("*.py")):
        rel = path.relative_to(SRC_ROOT).as_posix()
        if rel in ALLOWED_SYSTEM_TX_FILES:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fn = node.func
                name = (
                    fn.attr
                    if isinstance(fn, ast.Attribute)
                    else (fn.id if isinstance(fn, ast.Name) else "")
                )
                if name == "system_tx":
                    violations.append(f"{rel}:{node.lineno} calls system_tx() outside allowlist")
    assert not violations, "Unauthorized system_tx() calls:\n" + "\n".join(violations)


def test_all_tenant_tables_have_forced_rls_and_policy(db_migrated: None) -> None:
    with db.open_pool().connection() as conn:
        tables = conn.execute(
            """SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity,
                      EXISTS (
                        SELECT 1 FROM pg_policies p
                        WHERE p.schemaname = current_schema() AND p.tablename = c.relname
                      ) AS has_policy
               FROM pg_class c
               JOIN pg_namespace n ON n.oid = c.relnamespace
               WHERE n.nspname = current_schema() AND c.relkind = 'r'"""
        ).fetchall()
    failures: list[str] = []
    for row in tables:
        name = row["relname"]
        if name in NO_RLS_TABLES:
            continue
        if not row["relrowsecurity"] or not row["relforcerowsecurity"] or not row["has_policy"]:
            failures.append(
                f"{name}: rls={row['relrowsecurity']} force={row['relforcerowsecurity']} policy={row['has_policy']}"
            )
    assert not failures, "Tables missing forced RLS or policy:\n" + "\n".join(failures)


def test_cross_tenant_foreign_keys_include_workspace_id(db_migrated: None) -> None:
    with db.open_pool().connection() as conn:
        fks = conn.execute(
            """SELECT c.conname,
                      src.relname AS src_table,
                      dst.relname AS dst_table,
                      array_agg(sa.attname ORDER BY u.ord) AS src_cols
               FROM pg_constraint c
               JOIN pg_class src ON src.oid = c.conrelid
               JOIN pg_class dst ON dst.oid = c.confrelid
               JOIN pg_namespace n ON n.oid = src.relnamespace
               CROSS JOIN LATERAL unnest(c.conkey) WITH ORDINALITY AS u(attnum, ord)
               JOIN pg_attribute sa ON sa.attrelid = src.oid AND sa.attnum = u.attnum
               WHERE c.contype = 'f' AND n.nspname = current_schema()
               GROUP BY c.conname, src.relname, dst.relname"""
        ).fetchall()
    failures: list[str] = []
    for row in fks:
        if row["src_table"] in NON_TENANT_FK_TABLES or row["dst_table"] in NON_TENANT_FK_TABLES:
            continue
        if "workspace_id" not in list(row["src_cols"]):
            failures.append(
                f"FK {row['conname']} ({row['src_table']} -> {row['dst_table']}) omits workspace_id: {row['src_cols']}"
            )
    assert not failures, "Tenant FKs missing workspace_id:\n" + "\n".join(failures)

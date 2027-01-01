"""PgBouncer-safe psycopg3 connection pool and transaction-local Postgres RLS context.

Contract:
- `workspace_context(workspace_id, user_id)` binds tenant + caller into ContextVars.
- `tx()` opens a READ WRITE transaction as `sourdough_app` with `app.workspace_id`,
  `app.user_id`, `lock_timeout`, and `statement_timeout` set transaction-locally.
  When no workspace is bound, it still switches role and sets empty config values so
  every workspace table reads empty and every insert fails closed.
- `system_tx()` runs as the privileged connection owner (bypasses RLS) strictly for
  migrations, login/invite lookup, OAuth token exchange, and worker sweeps.
"""

from __future__ import annotations

import atexit
import json
import logging
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from sourdough.core.config import get_settings

log = logging.getLogger(__name__)
Conn = psycopg.Connection[dict[str, Any]]
APP_ROLE = "sourdough_app"

_DURATION_RE = re.compile(r"^(0|[1-9][0-9]{0,5}(ms|s|min|h))$")
_workspace_id: ContextVar[UUID | None] = ContextVar("sourdough_workspace_id", default=None)
_user_id: ContextVar[UUID | None] = ContextVar("sourdough_user_id", default=None)
_after_commit: ContextVar[list[Callable[[], None]] | None] = ContextVar(
    "sourdough_after_commit", default=None
)

_pool: ConnectionPool[Any] | None = None


def _json_default(obj: Any) -> Any:
    if isinstance(obj, UUID | Decimal):
        return str(obj)
    if isinstance(obj, datetime | date):
        return obj.isoformat()
    if isinstance(obj, set | frozenset | tuple):
        return list(obj)
    raise TypeError(f"{type(obj).__name__} is not JSON serializable")


def dumps(value: Any) -> str:
    return json.dumps(value, default=_json_default, sort_keys=True)


def jsonb(value: Any) -> Jsonb:
    return Jsonb(value, dumps=dumps)


def current_workspace_id() -> UUID | None:
    return _workspace_id.get()


def current_user_id() -> UUID | None:
    return _user_id.get()


@contextmanager
def workspace_context(workspace_id: UUID, user_id: UUID | None = None) -> Iterator[None]:
    ws_tok = _workspace_id.set(workspace_id)
    usr_tok = _user_id.set(user_id)
    try:
        yield
    finally:
        _user_id.reset(usr_tok)
        _workspace_id.reset(ws_tok)


def register_after_commit(callback: Callable[[], None]) -> None:
    """Queue a callback to run immediately after the enclosing `tx()` commits."""
    hooks = _after_commit.get()
    if hooks is None:
        callback()
    else:
        hooks.append(callback)


def _read_write(conn: psycopg.Connection[Any]) -> None:
    """Explicitly begin every transaction READ WRITE (defends against poisoned poolers)."""
    conn.read_only = False


def _configure(conn: psycopg.Connection[Any]) -> None:
    _read_write(conn)
    conn.execute("SET TIME ZONE 'UTC'")
    conn.commit()


def open_pool(conninfo: str | None = None) -> ConnectionPool[Any]:
    global _pool
    if _pool is None:
        s = get_settings()
        kwargs: dict[str, Any] = {"row_factory": dict_row}
        if s.db_pooler:
            kwargs["prepare_threshold"] = None
        _pool = ConnectionPool(
            conninfo or s.database_url,
            min_size=min(s.pool_min_size, s.pool_max_size),
            max_size=s.pool_max_size,
            kwargs=kwargs,
            configure=_read_write if s.db_pooler else _configure,
            check=ConnectionPool.check_connection,
            timeout=s.pool_timeout,
            max_waiting=max(8, 4 * s.pool_max_size),
            open=True,
        )
        atexit.register(close_pool)
    return _pool


def close_pool() -> None:
    global _pool
    if _pool is not None:
        try:
            _pool.close()
        finally:
            _pool = None


def _validated_duration(value: str) -> str:
    if not _DURATION_RE.match(value):
        raise ValueError(f"Invalid Postgres duration: {value!r}")
    return value


@contextmanager
def tx(
    *,
    lock_timeout: str | None = None,
    statement_timeout: str | None = None,
) -> Iterator[Conn]:
    """Open one RLS-enforced transaction as `sourdough_app`."""
    s = get_settings()
    lt = _validated_duration(lock_timeout or s.db_lock_timeout)
    st = _validated_duration(statement_timeout or s.db_statement_timeout)
    ws = str(_workspace_id.get() or "")
    usr = str(_user_id.get() or "")
    pending_hooks: list[Callable[[], None]] = []
    tok = _after_commit.set(pending_hooks)
    committed = False
    try:
        with open_pool().connection() as conn:
            with conn.transaction():
                conn.execute(f"SET LOCAL ROLE {APP_ROLE}")
                conn.execute(
                    "SELECT set_config('app.workspace_id', %s, true), "
                    "set_config('app.user_id', %s, true), "
                    "set_config('lock_timeout', %s, true), "
                    "set_config('statement_timeout', %s, true), "
                    "set_config('TimeZone', 'UTC', true)",
                    (ws, usr, lt, st),
                )
                yield conn
            committed = True
    finally:
        _after_commit.reset(tok)
    if committed:
        for cb in pending_hooks:
            try:
                cb()
            except Exception:
                log.exception("after-commit hook failed")


@contextmanager
def system_tx(
    *,
    lock_timeout: str | None = None,
    statement_timeout: str | None = None,
) -> Iterator[Conn]:
    """Privileged transaction bypassing RLS. Restricted to audited core bootstrap/auth paths."""
    s = get_settings()
    lt = _validated_duration(lock_timeout or s.db_lock_timeout)
    st = _validated_duration(statement_timeout or s.db_statement_timeout)
    with open_pool().connection() as conn, conn.transaction():
        conn.execute(
            "SELECT set_config('lock_timeout', %s, true), "
            "set_config('statement_timeout', %s, true), "
            "set_config('TimeZone', 'UTC', true)",
            (lt, st),
        )
        yield conn

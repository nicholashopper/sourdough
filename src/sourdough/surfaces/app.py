"""FastAPI application factory mounting core, domain, features, and UI surfaces."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from sourdough import __version__
from sourdough.core import action_exec, auth, db, mcp, oauth
from sourdough.core.errors import ApiError
from sourdough.domain.roles import register_domain_roles
from sourdough.surfaces import activity_ui, auth_ui, core_tools, queue_ui, settings_ui

log = logging.getLogger(__name__)

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
STATIC_DIR = Path(__file__).resolve().parent / "static"

# --- example_notes:begin ---
def _load_example_notes() -> tuple[Any, Any, Any] | None:
    import importlib

    try:
        routes_mod = importlib.import_module("sourdough.features.example_notes.routes")
        service_mod = importlib.import_module("sourdough.features.example_notes.service")
        tools_mod = importlib.import_module("sourdough.features.example_notes.tools")
    except ModuleNotFoundError as exc:
        if exc.name and exc.name.startswith("sourdough.features.example_notes"):
            return None
        raise
    return (routes_mod, service_mod, tools_mod)


_EXAMPLE_NOTES = _load_example_notes()
EXAMPLE_NOTES_MOUNTED = _EXAMPLE_NOTES is not None
HOME_PATH = "/notes" if EXAMPLE_NOTES_MOUNTED else "/queue"
# --- example_notes:end ---


def register_all() -> None:
    """Register domain roles, feature action kinds, and MCP tools (idempotent)."""
    register_domain_roles()
    core_tools.register_core_tools()
    # --- example_notes:register:begin ---
    if _EXAMPLE_NOTES is not None:
        _EXAMPLE_NOTES[1].register_actions()
        _EXAMPLE_NOTES[2].register_tools()
    # --- example_notes:register:end ---


def _sweeper_enabled() -> bool:
    raw = os.environ.get("SOURDOUGH_DISABLE_SWEEPER", "").strip().lower()
    return raw not in ("1", "true", "yes", "on")


def _sweeper_interval() -> float:
    raw = os.environ.get("SOURDOUGH_SWEEPER_INTERVAL", "2.0").strip()
    try:
        return max(0.25, float(raw))
    except ValueError:
        return 2.0


def run_sweep_once() -> dict[str, int]:
    """Run one synchronous sweeper pass across all workspaces (safe for background threads)."""
    workspace_ids = auth.list_workspace_ids()
    return action_exec.sweep_all_workspaces(workspace_ids)


async def _sweeper_loop(stop_event: asyncio.Event, interval: float) -> None:
    while not stop_event.is_set():
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
            break
        except TimeoutError:
            pass
        if stop_event.is_set():
            break
        try:
            await asyncio.to_thread(run_sweep_once)
        except Exception:
            log.warning("Background action sweeper pass failed", exc_info=True)


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    register_all()
    stop_event = asyncio.Event()
    sweeper_task: asyncio.Task[None] | None = None
    if _sweeper_enabled():
        sweeper_task = asyncio.create_task(_sweeper_loop(stop_event, _sweeper_interval()))
    try:
        yield
    finally:
        stop_event.set()
        if sweeper_task is not None:
            sweeper_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sweeper_task
        db.close_pool()


def create_app() -> FastAPI:
    register_all()
    application = FastAPI(
        title="Sourdough",
        version=__version__,
        lifespan=_lifespan,
    )
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
    templates.env.globals["home_path"] = HOME_PATH
    templates.env.globals["has_notes"] = EXAMPLE_NOTES_MOUNTED
    application.state.templates = templates
    application.state.home_path = HOME_PATH
    application.state.has_notes = EXAMPLE_NOTES_MOUNTED

    application.mount(
        "/static",
        StaticFiles(directory=str(STATIC_DIR), check_dir=False),
        name="static",
    )

    @application.exception_handler(ApiError)
    async def _api_error_handler(_request: Request, exc: ApiError) -> JSONResponse:
        headers: dict[str, str] = {}
        if exc.status_code == 429 and "retry_after" in exc.details:
            headers["Retry-After"] = str(exc.details["retry_after"])
        return JSONResponse(exc.to_dict(), status_code=exc.status_code, headers=headers)

    @application.get("/", include_in_schema=False)
    def root(request: Request) -> RedirectResponse:
        actor = auth.authenticate_cookie(request.cookies.get(auth.SESSION_COOKIE))
        return RedirectResponse(HOME_PATH if actor is not None else "/login", status_code=303)

    @application.get("/healthz")
    def healthz() -> dict[str, Any]:
        with db.open_pool().connection() as conn:
            conn.execute("SELECT 1").fetchone()
        return {"ok": True, "version": __version__}

    application.include_router(oauth.router)
    application.include_router(mcp.router)
    application.include_router(auth_ui.router)
    application.include_router(queue_ui.router)
    application.include_router(activity_ui.router)
    application.include_router(settings_ui.router)
    # --- example_notes:router:begin ---
    if _EXAMPLE_NOTES is not None:
        application.include_router(_EXAMPLE_NOTES[0].router)
    # --- example_notes:router:end ---
    return application


app = create_app()

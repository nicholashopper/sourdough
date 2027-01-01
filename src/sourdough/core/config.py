"""Environment-driven runtime configuration. Zero external API keys required for local boot."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class Settings:
    database_url: str
    migrate_database_url: str
    public_url: str
    session_secret: str
    cookie_secure: bool
    db_pooler: bool
    pool_min_size: int
    pool_max_size: int
    pool_timeout: float
    db_lock_timeout: str
    db_statement_timeout: str
    mcp_rate_limit: int
    decision_provider: str
    decision_model: str
    decision_api_key: str
    decision_base_url: str
    migrations_dir: Path
    skills_dir: Path
    demo_mode: bool = False
    allow_signup: bool = False
    auth_rate_limit: int = 30

    @property
    def is_https(self) -> bool:
        return self.public_url.startswith("https://")


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    root = _repo_root()
    database_url = os.environ.get(
        "DATABASE_URL", "postgresql://sourdough:sourdough@localhost:5432/sourdough"
    )
    migrate_url = os.environ.get("MIGRATE_DATABASE_URL", "").strip() or database_url
    migrations_env = os.environ.get("SOURDOUGH_MIGRATIONS_DIR", "").strip()
    public_url = os.environ.get("SOURDOUGH_PUBLIC_URL", "http://localhost:8000").rstrip("/")
    return Settings(
        database_url=database_url,
        migrate_database_url=migrate_url,
        public_url=public_url,
        session_secret=os.environ.get(
            "SOURDOUGH_SESSION_SECRET", "sourdough-local-dev-secret-change-me"
        ),
        cookie_secure=_env_bool("SOURDOUGH_COOKIE_SECURE", public_url.startswith("https://")),
        db_pooler=_env_bool("SOURDOUGH_DB_POOLER", False),
        pool_min_size=max(0, _env_int("SOURDOUGH_POOL_MIN", 1)),
        pool_max_size=max(1, _env_int("SOURDOUGH_POOL_MAX", 8)),
        pool_timeout=max(1.0, _env_float("SOURDOUGH_POOL_TIMEOUT", 8.0)),
        db_lock_timeout=os.environ.get("SOURDOUGH_DB_LOCK_TIMEOUT", "5s").strip() or "5s",
        db_statement_timeout=os.environ.get("SOURDOUGH_DB_STATEMENT_TIMEOUT", "30s").strip()
        or "30s",
        mcp_rate_limit=max(0, _env_int("SOURDOUGH_MCP_RATE_LIMIT", 120)),
        decision_provider=os.environ.get("DECISION_PROVIDER", "none").strip().lower() or "none",
        decision_model=os.environ.get("DECISION_MODEL", "").strip(),
        decision_api_key=os.environ.get("DECISION_API_KEY", "").strip(),
        decision_base_url=os.environ.get("DECISION_BASE_URL", "").strip().rstrip("/"),
        migrations_dir=Path(migrations_env) if migrations_env else root / "migrations",
        skills_dir=Path(__file__).resolve().parents[1] / "skills",
        demo_mode=_env_bool("SOURDOUGH_DEMO_MODE", False),
        allow_signup=_env_bool("SOURDOUGH_ALLOW_SIGNUP", False),
        auth_rate_limit=max(0, _env_int("SOURDOUGH_AUTH_RATE_LIMIT", 30)),
    )


def reset_settings_cache() -> None:
    """Clear cached settings (useful in tests after mutating os.environ)."""
    get_settings.cache_clear()

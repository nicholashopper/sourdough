"""Optional declarative agent roles.

Workspaces run cleanly in roleless mode (`ROLES = ()`) or define arbitrary custom roles
in `sourdough.domain.roles`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

AuthorityFloor = Literal["auto", "rule_escalated", "approve", "quorum"]
_AUTHORITY_ORDER: dict[AuthorityFloor, int] = {
    "auto": 0,
    "rule_escalated": 1,
    "approve": 2,
    "quorum": 3,
}


@dataclass(frozen=True)
class RoleSpec:
    slug: str
    label: str
    description: str = ""
    allowed_tools: frozenset[str] | None = None
    allowed_action_kinds: frozenset[str] | None = None
    authority_floor: AuthorityFloor | None = None
    skill_path: str | None = None


_ROLES: dict[str, RoleSpec] = {}


def register_roles(roles: tuple[RoleSpec, ...] | list[RoleSpec]) -> None:
    """Replace the active workspace role catalog (call at app startup from domain/roles.py)."""
    _ROLES.clear()
    for role in roles:
        _ROLES[role.slug] = role


def list_roles() -> tuple[RoleSpec, ...]:
    return tuple(_ROLES.values())


def get_role(slug: str | None) -> RoleSpec | None:
    if not slug:
        return None
    return _ROLES.get(slug)


def tool_allowed(role_slug: str | None, tool_name: str) -> bool:
    """Check whether an agent with `role_slug` may call `tool_name`.

    When no roles are defined (roleless mode) or `role_slug` is None, all tools are allowed.
    A role with `allowed_tools=None` or containing `"*"` allows all tools.
    If roles are defined and an unknown `role_slug` is supplied, access fails closed.
    """
    if not _ROLES or role_slug is None:
        return True
    role = _ROLES.get(role_slug)
    if role is None:
        return False
    if role.allowed_tools is None or "*" in role.allowed_tools:
        return True
    return tool_name in role.allowed_tools


def action_kind_allowed(role_slug: str | None, kind: str) -> bool:
    """Check whether an agent with `role_slug` may propose action kind `kind`."""
    if not _ROLES or role_slug is None:
        return True
    role = _ROLES.get(role_slug)
    if role is None:
        return False
    if role.allowed_action_kinds is None or "*" in role.allowed_action_kinds:
        return True
    return kind in role.allowed_action_kinds


def stricter_authority(a: AuthorityFloor, b: AuthorityFloor | None) -> AuthorityFloor:
    if b is None:
        return a
    return a if _AUTHORITY_ORDER[a] >= _AUTHORITY_ORDER[b] else b

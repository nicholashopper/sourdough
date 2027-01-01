"""Optional declarative agent roles for this workspace.

Leave `ROLES = ()` to run in roleless mode where every connected agent receives all workspace
tools and obeys the workspace authority dial. Add `RoleSpec` entries when you want scoped
agent capabilities (see `docs/patterns/add-roles.md`).
"""

from __future__ import annotations

from sourdough.core import roles
from sourdough.core.roles import RoleSpec

ROLES: tuple[RoleSpec, ...] = ()

# Example (uncomment or replace when your domain needs scoped roles):
# ROLES = (
#     RoleSpec(
#         slug="reader",
#         label="Reader",
#         description="Read-only research agent.",
#         allowed_tools=frozenset({"note_list", "kb_search", "action_list", "help"}),
#         allowed_action_kinds=frozenset(),
#     ),
#     RoleSpec(
#         slug="operator",
#         label="Operator",
#         description="Full workspace agent with human review floor.",
#         allowed_tools=frozenset({"*"}),
#         allowed_action_kinds=frozenset({"*"}),
#         authority_floor="rule_escalated",
#     ),
# )


def register_domain_roles() -> None:
    roles.register_roles(ROLES)

# Pattern: Add Optional Agent Roles

Sourdough runs roleless by default (`ROLES = ()`). Add roles only when you need different tool scopes or authority floors for different agents.

## Steps

1. Open `src/sourdough/domain/roles.py`.
2. Define one or more `RoleSpec` entries in `ROLES`:

```python
from sourdough.core.roles import RoleSpec

ROLES: tuple[RoleSpec, ...] = (
    RoleSpec(
        slug="researcher",
        label="Researcher",
        description="Read-only workspace research and KB drafting.",
        allowed_tools=frozenset({"note_list", "kb_search", "kb_create", "help"}),
        allowed_action_kinds=frozenset(),
    ),
    RoleSpec(
        slug="operator",
        label="Operator",
        description="Full tool access with mandatory rule_escalated floor.",
        allowed_tools=frozenset({"*"}),
        allowed_action_kinds=frozenset({"*"}),
        authority_floor="rule_escalated",
    ),
)
```

3. Restart the app. Both `/oauth/authorize` and `/settings` automatically display a role picker when `ROLES` is non-empty.
4. Add a test verifying disallowed tools return JSON-RPC `-32601` and lower authority modes respect `authority_floor`.

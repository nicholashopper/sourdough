"""Identity of the caller acting on a workspace."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

ActorKind = Literal["human", "agent", "system"]
MemberRole = Literal["owner", "admin", "member", "guest"]


@dataclass(frozen=True)
class Actor:
    kind: ActorKind
    name: str
    workspace_id: UUID
    user_id: UUID | None = None
    member_role: MemberRole | None = None
    agent_id: UUID | None = None
    agent_role_slug: str | None = None
    request_id: str | None = None

    @classmethod
    def human(
        cls,
        *,
        workspace_id: UUID,
        user_id: UUID,
        name: str = "human",
        member_role: MemberRole = "member",
        request_id: str | None = None,
    ) -> Actor:
        return cls(
            kind="human",
            name=name,
            workspace_id=workspace_id,
            user_id=user_id,
            member_role=member_role,
            request_id=request_id,
        )

    @classmethod
    def agent(
        cls,
        *,
        workspace_id: UUID,
        user_id: UUID,
        agent_id: UUID,
        name: str,
        member_role: MemberRole = "member",
        role_slug: str | None = None,
        request_id: str | None = None,
    ) -> Actor:
        return cls(
            kind="agent",
            name=name,
            workspace_id=workspace_id,
            user_id=user_id,
            member_role=member_role,
            agent_id=agent_id,
            agent_role_slug=role_slug,
            request_id=request_id,
        )

    @classmethod
    def system(
        cls,
        workspace_id: UUID,
        name: str = "system",
        *,
        request_id: str | None = None,
    ) -> Actor:
        return cls(
            kind="system",
            name=name,
            workspace_id=workspace_id,
            request_id=request_id,
        )

    @property
    def is_human(self) -> bool:
        return self.kind == "human" and self.user_id is not None

    @property
    def is_admin(self) -> bool:
        return self.is_human and self.member_role in ("owner", "admin")

    @property
    def is_guest(self) -> bool:
        return self.is_human and self.member_role == "guest"

    @property
    def can_write(self) -> bool:
        return self.is_human and self.member_role in ("owner", "admin", "member")

    @property
    def can_approve(self) -> bool:
        return self.is_human and self.member_role in ("owner", "admin", "member")

    @property
    def can_manage_agents(self) -> bool:
        return self.is_human and self.member_role in ("owner", "admin", "member")

import uuid
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import SESSION_COOKIE, decode_session_token
from app.db.session import get_db
from app.models import Role, User, Workspace, WorkspaceMember
from app.services.audit import RequestContext

DB = Annotated[Session, Depends(get_db)]


@dataclass
class CurrentMember:
    user: User
    workspace: Workspace
    role: Role

    @property
    def user_id(self) -> uuid.UUID:
        return self.user.id

    @property
    def workspace_id(self) -> uuid.UUID:
        return self.workspace.id


def request_context(request: Request) -> RequestContext:
    return RequestContext(
        ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )


def get_current_member(request: Request, db: DB) -> CurrentMember:
    token = request.cookies.get(SESSION_COOKIE)
    claims = decode_session_token(token) if token else None
    if not claims:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    try:
        user_id = uuid.UUID(claims["sub"])
        workspace_id = uuid.UUID(claims["ws"])
    except (KeyError, ValueError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid session") from None
    # Membership and role are re-read on every request so revocation is immediate.
    row = db.execute(
        select(WorkspaceMember, User, Workspace)
        .join(User, User.id == WorkspaceMember.user_id)
        .join(Workspace, Workspace.id == WorkspaceMember.workspace_id)
        .where(WorkspaceMember.user_id == user_id, WorkspaceMember.workspace_id == workspace_id)
    ).first()
    if not row or not row.User.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session no longer valid")
    return CurrentMember(user=row.User, workspace=row.Workspace, role=row.WorkspaceMember.role)


Member = Annotated[CurrentMember, Depends(get_current_member)]


def require_roles(*roles: Role):
    def dep(member: Member) -> CurrentMember:
        if member.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Your role does not allow this action")
        return member

    return dep


Operator = Annotated[CurrentMember, Depends(require_roles(Role.owner, Role.admin, Role.growth_lead))]
Admin = Annotated[CurrentMember, Depends(require_roles(Role.owner, Role.admin))]

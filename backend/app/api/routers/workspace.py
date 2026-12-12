import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select

from app.api.deps import DB, Admin, Member, Operator, request_context
from app.core.security import MIN_PASSWORD_LENGTH, hash_password
from app.models import Role, Suppression, SuppressionReason, User, WorkspaceMember
from app.services.audit import RequestContext, record_audit
from app.services.domains import InvalidDomain, normalize_website
from app.services.outreach.common import address_keys

router = APIRouter(prefix="/workspace", tags=["workspace"])


class WorkspaceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    timezone: str | None = Field(default=None, max_length=64)


class MemberCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)
    role: Role
    temporary_password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=200)


class RoleUpdate(BaseModel):
    role: Role


class SuppressionCreate(BaseModel):
    email: EmailStr | None = None
    domain: str | None = Field(default=None, max_length=253)
    note: str | None = Field(default=None, max_length=500)


@router.get("")
def get_workspace(member: Member) -> dict:
    ws = member.workspace
    return {"id": str(ws.id), "name": ws.name, "timezone": ws.timezone, "role": member.role}


@router.patch("")
def update_workspace(body: WorkspaceUpdate, member: Admin, db: DB, ctx: RequestContext = Depends(request_context)) -> dict:
    ws = member.workspace
    before = {"name": ws.name, "timezone": ws.timezone}
    if body.timezone:
        try:
            ZoneInfo(body.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown time zone") from None
        ws.timezone = body.timezone
    if body.name:
        ws.name = body.name.strip()
    db.add(ws)
    record_audit(db, workspace_id=ws.id, actor_user_id=member.user_id, action="workspace.updated",
                 entity_type="workspace", entity_id=ws.id, before=before,
                 after={"name": ws.name, "timezone": ws.timezone}, ctx=ctx)
    db.commit()
    return {"id": str(ws.id), "name": ws.name, "timezone": ws.timezone}


@router.get("/members")
def list_members(member: Member, db: DB) -> list[dict]:
    rows = db.execute(
        select(WorkspaceMember, User).join(User, User.id == WorkspaceMember.user_id)
        .where(WorkspaceMember.workspace_id == member.workspace_id).order_by(WorkspaceMember.created_at)
    ).all()
    return [{"user_id": str(u.id), "email": u.email, "full_name": u.full_name, "role": m.role,
             "last_login_at": u.last_login_at, "is_active": u.is_active} for m, u in rows]


@router.post("/members", status_code=status.HTTP_201_CREATED)
def add_member(body: MemberCreate, member: Admin, db: DB, ctx: RequestContext = Depends(request_context)) -> dict:
    if body.role == Role.owner and member.role != Role.owner:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an owner can add another owner")
    email = body.email.lower()
    user = db.scalar(select(User).where(func.lower(User.email) == email))
    if user is None:
        user = User(email=email, full_name=body.full_name.strip(), password_hash=hash_password(body.temporary_password))
        db.add(user)
        db.flush()
    elif db.scalar(select(WorkspaceMember).where(WorkspaceMember.workspace_id == member.workspace_id,
                                                  WorkspaceMember.user_id == user.id)):
        raise HTTPException(status.HTTP_409_CONFLICT, "This person is already a member")
    db.add(WorkspaceMember(workspace_id=member.workspace_id, user_id=user.id, role=body.role))
    record_audit(db, workspace_id=member.workspace_id, actor_user_id=member.user_id, action="member.added",
                 entity_type="user", entity_id=user.id, after={"email": email, "role": body.role.value}, ctx=ctx)
    db.commit()
    return {"user_id": str(user.id), "email": email, "role": body.role}


@router.patch("/members/{user_id}")
def change_role(user_id: uuid.UUID, body: RoleUpdate, member: Admin, db: DB,
                ctx: RequestContext = Depends(request_context)) -> dict:
    m = db.scalar(select(WorkspaceMember).where(WorkspaceMember.workspace_id == member.workspace_id,
                                                WorkspaceMember.user_id == user_id))
    if not m:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Member not found")
    if (m.role == Role.owner or body.role == Role.owner) and member.role != Role.owner:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an owner can change ownership roles")
    if m.role == Role.owner and body.role != Role.owner:
        owners = db.scalar(select(func.count()).select_from(WorkspaceMember).where(
            WorkspaceMember.workspace_id == member.workspace_id, WorkspaceMember.role == Role.owner))
        if owners <= 1:
            raise HTTPException(status.HTTP_409_CONFLICT, "A workspace must keep at least one owner")
    before = m.role
    m.role = body.role
    record_audit(db, workspace_id=member.workspace_id, actor_user_id=member.user_id, action="member.role_changed",
                 entity_type="user", entity_id=user_id, before={"role": before.value}, after={"role": body.role.value},
                 ctx=ctx)
    db.commit()
    return {"user_id": str(user_id), "role": m.role}


@router.get("/suppressions")
def list_suppressions(member: Member, db: DB) -> list[dict]:
    rows = db.scalars(select(Suppression).where(Suppression.workspace_id == member.workspace_id)
                      .order_by(Suppression.created_at.desc())).all()
    return [{"id": str(s.id), "email": s.email, "domain": s.domain, "reason": s.reason, "note": s.note,
             "created_at": s.created_at} for s in rows]


@router.post("/suppressions", status_code=status.HTTP_201_CREATED)
def add_suppression(body: SuppressionCreate, member: Operator, db: DB,
                    ctx: RequestContext = Depends(request_context)) -> dict:
    if bool(body.email) == bool(body.domain):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Provide either an email address or a domain")
    email = body.email.lower() if body.email else None
    domain = None
    if body.domain:
        try:
            domain = normalize_website(body.domain).domain
        except InvalidDomain as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Invalid domain: {exc}") from None
    existing = db.scalar(select(Suppression).where(
        Suppression.workspace_id == member.workspace_id,
        Suppression.email.in_(address_keys(email))
        if email else (Suppression.domain == domain)))
    if existing:
        raise HTTPException(status.HTTP_409_CONFLICT, "Already suppressed")
    s = Suppression(workspace_id=member.workspace_id, email=email, domain=domain, reason=SuppressionReason.manual,
                    note=body.note, created_by=member.user_id)
    db.add(s)
    db.flush()
    record_audit(db, workspace_id=member.workspace_id, actor_user_id=member.user_id, action="suppression.added",
                 entity_type="suppression", entity_id=s.id, after={"email": email, "domain": domain}, ctx=ctx)
    db.commit()
    return {"id": str(s.id), "email": email, "domain": domain, "reason": s.reason}


@router.delete("/suppressions/{suppression_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_suppression(suppression_id: uuid.UUID, member: Admin, db: DB,
                       ctx: RequestContext = Depends(request_context)) -> None:
    s = db.scalar(select(Suppression).where(Suppression.id == suppression_id,
                                            Suppression.workspace_id == member.workspace_id))
    if not s:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if s.reason in (SuppressionReason.unsubscribe, SuppressionReason.complaint):
        raise HTTPException(status.HTTP_409_CONFLICT, "Opt-outs and complaints cannot be removed")
    record_audit(db, workspace_id=member.workspace_id, actor_user_id=member.user_id, action="suppression.removed",
                 entity_type="suppression", entity_id=s.id, before={"email": s.email, "domain": s.domain}, ctx=ctx)
    db.delete(s)
    db.commit()

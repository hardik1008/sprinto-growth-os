import time
from collections import defaultdict, deque
from datetime import UTC, datetime
from threading import Lock

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select

from app.api.deps import DB, Member, request_context
from app.core.config import get_settings
from app.core.security import (
    MIN_PASSWORD_LENGTH,
    SESSION_COOKIE,
    create_session_token,
    hash_password,
    verify_password,
)
from app.models import ActorType, Role, User, Workspace, WorkspaceMember
from app.services.audit import RequestContext, record_audit

router = APIRouter(prefix="/auth", tags=["auth"])


class _LoginLimiter:
    """Sliding-window limiter per (ip, email). In-process; replaced by Redis buckets in M2."""

    def __init__(self, limit: int = 10, window_s: int = 300):
        self.limit, self.window = limit, window_s
        self.hits: dict[str, deque[float]] = defaultdict(deque)
        self.lock = Lock()

    def check(self, key: str) -> bool:
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(now)
            return True

    def reset(self) -> None:
        with self.lock:
            self.hits.clear()


login_limiter = _LoginLimiter()


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=200)
    full_name: str = Field(min_length=1, max_length=200)
    workspace_name: str = Field(min_length=1, max_length=200)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=200)


class SessionOut(BaseModel):
    user: dict
    workspace: dict
    role: Role


def _set_cookie(response: Response, token: str) -> None:
    s = get_settings()
    response.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        secure=s.cookie_secure,
        samesite="lax",
        max_age=s.session_ttl_hours * 3600,
        path="/",
    )


def _session_out(user: User, ws: Workspace, role: Role) -> SessionOut:
    return SessionOut(
        user={"id": str(user.id), "email": user.email, "full_name": user.full_name},
        workspace={"id": str(ws.id), "name": ws.name, "timezone": ws.timezone},
        role=role,
    )


@router.get("/registration-status")
def registration_status(db: DB) -> dict:
    """Tells the sign-in page whether self-registration is possible (first user, or explicitly enabled)."""
    has_users = db.scalar(select(func.count()).select_from(User)) > 0
    return {"open": (not has_users) or get_settings().allow_open_registration, "has_users": has_users}


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(
    body: RegisterIn, response: Response, db: DB, ctx: RequestContext = Depends(request_context)
) -> SessionOut:
    has_users = db.scalar(select(func.count()).select_from(User)) > 0
    if has_users and not get_settings().allow_open_registration:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Registration is closed. Ask a workspace admin to add you.")
    email = body.email.lower()
    if db.scalar(select(User).where(func.lower(User.email) == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")

    user = User(email=email, password_hash=hash_password(body.password), full_name=body.full_name.strip(),
                last_login_at=datetime.now(UTC))
    ws = Workspace(name=body.workspace_name.strip())
    db.add_all([user, ws])
    db.flush()
    db.add(WorkspaceMember(workspace_id=ws.id, user_id=user.id, role=Role.owner))
    record_audit(db, workspace_id=ws.id, actor_user_id=user.id, action="workspace.created", entity_type="workspace",
                 entity_id=ws.id, after={"name": ws.name}, ctx=ctx)
    record_audit(db, workspace_id=ws.id, actor_user_id=user.id, action="auth.registered", entity_type="user",
                 entity_id=user.id, after={"email": email}, ctx=ctx)
    db.commit()
    _set_cookie(response, create_session_token(user.id, ws.id))
    return _session_out(user, ws, Role.owner)


@router.post("/login")
def login(
    body: LoginIn, request: Request, response: Response, db: DB, ctx: RequestContext = Depends(request_context)
) -> SessionOut:
    email = body.email.lower()
    if not login_limiter.check(f"{ctx.ip}|{email}"):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many sign-in attempts. Try again in a few minutes.")
    user = db.scalar(select(User).where(func.lower(User.email) == email))
    if not user or not user.is_active or not verify_password(user.password_hash, body.password):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password")
    membership = db.scalar(
        select(WorkspaceMember).where(WorkspaceMember.user_id == user.id).order_by(WorkspaceMember.created_at)
    )
    if not membership:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Your account is not a member of any workspace")
    ws = db.get(Workspace, membership.workspace_id)
    user.last_login_at = datetime.now(UTC)
    record_audit(db, workspace_id=ws.id, actor_user_id=user.id, action="auth.login", entity_type="user",
                 entity_id=user.id, ctx=ctx)
    db.commit()
    _set_cookie(response, create_session_token(user.id, ws.id))
    return _session_out(user, ws, membership.role)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.get("/me")
def me(member: Member) -> SessionOut:
    return _session_out(member.user, member.workspace, member.role)

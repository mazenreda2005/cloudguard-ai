"""Session and user management routes."""

import uuid

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlalchemy import select

from app.api.deps import SESSION_COOKIE, Admin, SessionDep, SettingsDep, Viewer, get_or_404
from app.api.schemas import LoginIn, UserIn, UserOut, UserPatch
from app.models import Role, User
from app.security import hash_password
from app.services import accounts, audit

router = APIRouter(tags=["accounts"])


@router.post("/auth/login", response_model=UserOut)
def login(body: LoginIn, request: Request, response: Response, session: SessionDep, settings: SettingsDep) -> User:
    address = request.client.host if request.client else "unknown"
    try:
        user, token = accounts.login(session, body.email, body.password, address, settings)
    except accounts.TooManyAttempts:
        raise HTTPException(429, "Too many failed sign-ins. Try again in 15 minutes.") from None
    except accounts.LoginError:
        raise HTTPException(401, "The email address or password is not correct.") from None
    response.set_cookie(
        SESSION_COOKIE, token, max_age=settings.session_hours * 3600, httponly=True, samesite="strict",
        secure=settings.cookie_secure, path="/api",
    )  # fmt: skip
    return user


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, response: Response, session: SessionDep, settings: SettingsDep) -> None:
    if token := request.cookies.get(SESSION_COOKIE):
        accounts.logout(session, token)
    response.delete_cookie(SESSION_COOKIE, path="/api", httponly=True, samesite="strict", secure=settings.cookie_secure)


@router.get("/auth/me", response_model=UserOut)
def me(user: Viewer) -> User:
    return user


@router.get("/users", response_model=list[UserOut])
def list_users(session: SessionDep, _: Admin) -> list[User]:
    return list(session.scalars(select(User).order_by(User.email)))


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(body: UserIn, session: SessionDep, admin: Admin) -> User:
    if session.scalar(select(User.id).where(User.email == body.email)):
        raise HTTPException(409, "An account with this email address already exists.")
    return accounts.create_user(session, body.email, body.password, body.role, admin.email)


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: uuid.UUID, body: UserPatch, session: SessionDep, admin: Admin) -> User:
    user = get_or_404(session, User, user_id, with_for_update=True)
    loses_admin = (body.role and body.role != Role.ADMIN) or body.is_active is False
    if user.role == Role.ADMIN and user.is_active and loses_admin and accounts.active_admins(session) <= 1:
        raise HTTPException(409, "This is the only active administrator. Add another one first.")
    if body.role:
        user.role = body.role
    if body.is_active is not None:
        user.is_active = body.is_active
    if body.password:
        user.password_hash = hash_password(body.password)
    if body.password or body.is_active is False:
        accounts.end_sessions(session, user)
    changes = body.model_dump(exclude_none=True, exclude={"password"}) | {"password_changed": bool(body.password)}
    audit.record(
        session, actor=admin.email, action="user.updated", entity_type="user", entity_id=user.id, detail=changes
    )
    return user

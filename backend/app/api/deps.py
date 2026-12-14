"""Shared request dependencies: database session, current user, role checks."""

import uuid
from collections.abc import Callable, Iterator
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import session_scope
from app.models import Role, User, UserSession, utcnow
from app.security import sha256_hex

SESSION_COOKIE = "cloudguard_session"


def get_session() -> Iterator[Session]:
    with session_scope() as session:
        yield session


# Function scope commits before the response is sent, so a client that gets a
# success response can rely on the change being stored.
SessionDep = Annotated[Session, Depends(get_session, scope="function")]
SettingsDep = Annotated[Settings, Depends(get_settings)]


def current_user(request: Request, session: SessionDep) -> User:
    token = request.cookies.get(SESSION_COOKIE)
    stored = session.get(UserSession, sha256_hex(token)) if token else None
    if stored is None or stored.expires_at <= utcnow() or not stored.user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to continue.")
    return stored.user


def require(role: Role) -> Callable[..., User]:
    def check(user: Annotated[User, Depends(current_user)]) -> User:
        if Role(user.role).rank < role.rank:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"This action needs the {role.value} role.")
        return user

    return check


Viewer = Annotated[User, Depends(require(Role.VIEWER))]
Analyst = Annotated[User, Depends(require(Role.ANALYST))]
Reviewer = Annotated[User, Depends(require(Role.REVIEWER))]
Admin = Annotated[User, Depends(require(Role.ADMIN))]


def get_or_404[T](session: Session, model: type[T], key: uuid.UUID, **options: Any) -> T:
    if (row := session.get(model, key, **options)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"This {model.__name__.lower()} does not exist.")
    return row

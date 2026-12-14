"""Accounts, login throttling and sessions."""

from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import session_scope
from app.models import LoginAttempt, Role, User, UserSession, utcnow
from app.security import DUMMY_HASH, hash_password, new_session_token, sha256_hex, verify_password
from app.services import audit

WINDOW = timedelta(minutes=15)
MAX_PER_ACCOUNT = 5
MAX_PER_ADDRESS = 50


class LoginError(Exception):
    """Wrong credentials."""


class TooManyAttempts(Exception):
    """Login is paused for this account or address."""


def _keys(email: str, address: str) -> dict[str, int]:
    """Throttling keys and their limits. Hashed, so the table holds no addresses."""
    return {
        sha256_hex(f"account:{email}:{address}"): MAX_PER_ACCOUNT,
        sha256_hex(f"address:{address}"): MAX_PER_ADDRESS,
    }


def login(session: Session, email: str, password: str, address: str, settings: Settings) -> tuple[User, str]:
    """Check credentials and return the user with a new session token."""
    keys = _keys(email, address)
    rows = session.execute(
        select(LoginAttempt.key, func.count())
        .where(LoginAttempt.key.in_(keys), LoginAttempt.created_at > utcnow() - WINDOW)
        .group_by(LoginAttempt.key)
    )
    attempts = dict(rows.all())
    if any(attempts.get(key, 0) >= limit for key, limit in keys.items()):
        raise TooManyAttempts
    user = session.scalar(select(User).where(User.email == email))
    valid = verify_password(password, user.password_hash if user else DUMMY_HASH)
    if user is None or not valid or not user.is_active:
        # Own transaction: the request's one is rolled back when the login fails.
        with session_scope() as own:
            own.add_all(LoginAttempt(key=key) for key in keys)
            audit.record(
                own, actor=email, action="login.failed", entity_type="user", entity_id=user.id if user else "-"
            )
        raise LoginError
    session.execute(delete(LoginAttempt).where(LoginAttempt.key == next(iter(keys))))
    session.execute(delete(LoginAttempt).where(LoginAttempt.created_at < utcnow() - WINDOW))
    session.execute(delete(UserSession).where(UserSession.expires_at < utcnow()))
    token = new_session_token()
    expires = utcnow() + timedelta(hours=settings.session_hours)
    session.add(UserSession(token_hash=sha256_hex(token), user_id=user.id, expires_at=expires))
    audit.record(session, actor=user.email, action="login.succeeded", entity_type="user", entity_id=user.id)
    return user, token


def logout(session: Session, token: str) -> None:
    session.execute(delete(UserSession).where(UserSession.token_hash == sha256_hex(token)))


def end_sessions(session: Session, user: User) -> None:
    session.execute(delete(UserSession).where(UserSession.user_id == user.id))


def create_user(session: Session, email: str, password: str, role: Role, actor: str) -> User:
    user = User(email=email, password_hash=hash_password(password), role=role)
    session.add(user)
    session.flush()
    audit.record(
        session, actor=actor, action="user.created", entity_type="user", entity_id=user.id,
        detail={"email": email, "role": role},
    )  # fmt: skip
    return user


def active_admins(session: Session) -> int:
    return session.scalar(select(func.count()).where(User.role == Role.ADMIN, User.is_active)) or 0


def bootstrap_admin(settings: Settings) -> None:
    """Create the first administrator from the environment, only while there are no users."""
    if not settings.bootstrap_admin_email or not settings.bootstrap_admin_password:
        return
    with session_scope() as session:
        if not session.scalar(select(func.count()).select_from(User)):
            password = settings.bootstrap_admin_password.get_secret_value()
            create_user(session, settings.bootstrap_admin_email.strip().lower(), password, Role.ADMIN, audit.SYSTEM)

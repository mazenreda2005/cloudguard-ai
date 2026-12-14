"""Append-only audit trail with a hash chain."""

import hashlib
import json
from datetime import datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import AuditEntry, utcnow

GENESIS = "0" * 64
SYSTEM = "system"
_LOCK_KEY = 0x434C4F5544  # any constant; serializes writers so the chain cannot fork


def _digest(prev: str, at: datetime, *fields: object) -> str:
    """Hash the previous entry's hash, the time, and every stored field in a fixed order."""
    body = json.dumps([prev, at.isoformat(), *fields], sort_keys=True)
    return hashlib.sha256(body.encode()).hexdigest()


def record(
    session: Session, *, actor: str, action: str, entity_type: str, entity_id: object,
    project_id: object | None = None, detail: dict[str, Any] | None = None,
) -> AuditEntry:  # fmt: skip
    """Write an entry in the caller's transaction, so an action and its record commit together."""
    session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _LOCK_KEY})
    prev = session.scalar(select(AuditEntry.hash).order_by(AuditEntry.id.desc()).limit(1)) or GENESIS
    # Round-trip through JSON so the stored value hashes the same when read back.
    clean: dict[str, Any] = json.loads(json.dumps(detail or {}, default=str))
    now, project = utcnow(), str(project_id) if project_id else None
    entry = AuditEntry(
        created_at=now, actor=actor, action=action, entity_type=entity_type, entity_id=str(entity_id),
        project_id=project, detail=clean, prev_hash=prev,
        hash=_digest(prev, now, actor, action, entity_type, str(entity_id), project, clean),
    )  # fmt: skip
    session.add(entry)
    session.flush()
    return entry


def verify_chain(session: Session) -> tuple[int, int | None]:
    """Return (entries checked, id of the first broken entry or None)."""
    prev, count = GENESIS, 0
    for e in session.scalars(select(AuditEntry).order_by(AuditEntry.id).execution_options(yield_per=500)):
        at = e.created_at.astimezone(utcnow().tzinfo)
        expected = _digest(prev, at, e.actor, e.action, e.entity_type, e.entity_id, e.project_id, e.detail)
        if e.prev_hash != prev or e.hash != expected:
            return count, e.id
        prev, count = e.hash, count + 1
    return count, None

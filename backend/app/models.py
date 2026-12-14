"""SQLAlchemy models. See docs/DATABASE.md for the diagram and integrity rules."""

import enum
import uuid
from datetime import UTC, datetime
from typing import Any, ClassVar

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

EMBEDDING_DIMENSIONS = 384


def utcnow() -> datetime:
    return datetime.now(UTC)


class Role(enum.StrEnum):
    VIEWER = "viewer"
    ANALYST = "analyst"
    REVIEWER = "reviewer"
    ADMIN = "admin"

    @property
    def rank(self) -> int:
        return list(Role).index(self)


class Severity(enum.StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"

    @property
    def rank(self) -> int:
        """0 is the most severe."""
        return list(Severity).index(self)


class SnapshotKind(enum.StrEnum):
    ORIGINAL = "original"
    WORKING = "working"


class ScanStatus(enum.StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"


class JobStatus(enum.StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class RemediationStatus(enum.StrEnum):
    GENERATING = "generating"
    BLOCKED = "blocked"
    FAILED = "failed"
    PROPOSED = "proposed"
    APPROVED = "approved"
    REJECTED = "rejected"
    APPLIED = "applied"
    VERIFIED = "verified"
    UNRESOLVED = "unresolved"
    REGRESSED = "regressed"


class Base(DeclarativeBase):
    type_annotation_map: ClassVar = {
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
        list[dict[str, Any]]: JSONB,
        list[str]: ARRAY(Text),
        uuid.UUID: UUID(as_uuid=True),
    }


class IdMixin:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)


class CreatedMixin:
    created_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)


class User(IdMixin, CreatedMixin, Base):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(16))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class UserSession(CreatedMixin, Base):
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    expires_at: Mapped[datetime]
    user: Mapped[User] = relationship()


class LoginAttempt(CreatedMixin, Base):
    """Failed logins, used for throttling. Kept in the database so a restart does not reset it."""

    __tablename__ = "login_attempts"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(64), index=True)


class Project(IdMixin, CreatedMixin, Base):
    __tablename__ = "projects"
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    current_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("snapshots.id", use_alter=True, name="fk_projects_current_snapshot")
    )
    snapshots: Mapped[list["Snapshot"]] = relationship(
        back_populates="project", foreign_keys="Snapshot.project_id", order_by="Snapshot.created_at"
    )
    creator: Mapped[User] = relationship()


class Snapshot(IdMixin, CreatedMixin, Base):
    __tablename__ = "snapshots"
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("snapshots.id"))
    kind: Mapped[str] = mapped_column(String(16))
    comparison: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    project: Mapped[Project] = relationship(back_populates="snapshots", foreign_keys=[project_id])
    files: Mapped[list["SnapshotFile"]] = relationship(order_by="SnapshotFile.path")


class SnapshotFile(Base):
    __tablename__ = "snapshot_files"
    snapshot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("snapshots.id", ondelete="CASCADE"), primary_key=True)
    path: Mapped[str] = mapped_column(String(300), primary_key=True)
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int]
    content: Mapped[str] = mapped_column(Text)


class Scan(IdMixin, CreatedMixin, Base):
    __tablename__ = "scans"
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    snapshot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("snapshots.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(16), default=ScanStatus.QUEUED)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    error: Mapped[str | None] = mapped_column(Text)
    ai_review_status: Mapped[str | None] = mapped_column(String(16))
    ai_review_error: Mapped[str | None] = mapped_column(Text)
    snapshot: Mapped[Snapshot] = relationship()
    project: Mapped[Project] = relationship()
    tool_runs: Mapped[list["ScannerRun"]] = relationship(order_by="ScannerRun.tool")
    issues: Mapped[list["Issue"]] = relationship(back_populates="scan")


class ScannerRun(IdMixin, Base):
    __tablename__ = "scanner_runs"
    scan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("scans.id", ondelete="CASCADE"), index=True)
    tool: Mapped[str] = mapped_column(String(16))
    version: Mapped[str] = mapped_column(String(40), default="")
    ok: Mapped[bool]
    finding_count: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)


remediation_issues = Table(
    "remediation_issues",
    Base.metadata,
    Column("remediation_id", ForeignKey("remediations.id", ondelete="CASCADE"), primary_key=True),
    Column("issue_id", ForeignKey("issues.id", ondelete="CASCADE"), primary_key=True),
)


class Issue(IdMixin, Base):
    """Findings from any tool about the same control on the same resource."""

    __tablename__ = "issues"
    __table_args__ = (UniqueConstraint("scan_id", "issue_key"),)
    scan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("scans.id", ondelete="CASCADE"), index=True)
    issue_key: Mapped[str] = mapped_column(String(64))
    control_id: Mapped[str | None] = mapped_column(String(80))
    title: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(16))
    category: Mapped[str] = mapped_column(String(40))
    file_path: Mapped[str] = mapped_column(String(300))
    resource: Mapped[str] = mapped_column(String(300))
    start_line: Mapped[int]
    end_line: Mapped[int]
    tools: Mapped[list[str]]
    scan: Mapped[Scan] = relationship(back_populates="issues")
    findings: Mapped[list["Finding"]] = relationship(order_by="Finding.tool")
    analyses: Mapped[list["Analysis"]] = relationship(order_by="Analysis.created_at.desc()")
    remediations: Mapped[list["Remediation"]] = relationship(
        secondary=remediation_issues, back_populates="issues", order_by="Remediation.created_at.desc()"
    )


class Finding(IdMixin, Base):
    __tablename__ = "findings"
    issue_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("issues.id", ondelete="CASCADE"), index=True)
    tool: Mapped[str] = mapped_column(String(16))
    rule_id: Mapped[str] = mapped_column(String(80))
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, default="")
    severity: Mapped[str] = mapped_column(String(16))
    start_line: Mapped[int]
    end_line: Mapped[int]
    guideline_url: Mapped[str | None] = mapped_column(Text)
    is_mock: Mapped[bool] = mapped_column(Boolean, default=False)


class Analysis(IdMixin, CreatedMixin, Base):
    __tablename__ = "analyses"
    issue_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("issues.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(16), default=JobStatus.QUEUED)
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(120), default="")
    is_mock: Mapped[bool]
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    sources: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)


class Remediation(IdMixin, CreatedMixin, Base):
    __tablename__ = "remediations"
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    scan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("scans.id", ondelete="CASCADE"))
    snapshot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("snapshots.id"))
    status: Mapped[str] = mapped_column(String(16), default=RemediationStatus.GENERATING, index=True)
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(120), default="")
    is_mock: Mapped[bool]
    summary: Mapped[str] = mapped_column(Text, default="")
    rationale: Mapped[str] = mapped_column(Text, default="")
    side_effects: Mapped[str] = mapped_column(Text, default="")
    edits: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    diff: Mapped[str] = mapped_column(Text, default="")
    diff_sha256: Mapped[str | None] = mapped_column(String(64))
    guardrail_errors: Mapped[list[str]] = mapped_column(default=list)
    sources: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    requested_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None]
    review_note: Mapped[str] = mapped_column(Text, default="")
    applied_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("snapshots.id"))
    verification: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    issues: Mapped[list[Issue]] = relationship(secondary=remediation_issues, back_populates="remediations")
    project: Mapped[Project] = relationship()
    requester: Mapped[User] = relationship(foreign_keys=[requested_by])
    reviewer: Mapped[User | None] = relationship(foreign_keys=[reviewed_by])


class AuditEntry(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)
    actor: Mapped[str] = mapped_column(String(254))
    action: Mapped[str] = mapped_column(String(60), index=True)
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str] = mapped_column(String(64), index=True)
    project_id: Mapped[str | None] = mapped_column(String(64), index=True)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class Job(CreatedMixin, Base):
    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_claim", "queue", "status", "run_after"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    queue: Mapped[str] = mapped_column(String(16))
    kind: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(16), default=JobStatus.QUEUED)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    run_after: Mapped[datetime] = mapped_column(default=utcnow)
    locked_at: Mapped[datetime | None]
    error: Mapped[str | None] = mapped_column(Text)


class WorkerHeartbeat(Base):
    __tablename__ = "worker_heartbeats"
    queue: Mapped[str] = mapped_column(String(16), primary_key=True)
    seen_at: Mapped[datetime]
    info: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class LlmUsage(CreatedMixin, Base):
    """One row per paid call, used for the daily token limit."""

    __tablename__ = "llm_usage"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(120))
    purpose: Mapped[str] = mapped_column(String(16))
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]


class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"
    __table_args__ = (Index("ix_knowledge_tsv", "tsv", postgresql_using="gin"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    corpus_hash: Mapped[str] = mapped_column(String(64), index=True)
    document: Mapped[str] = mapped_column(String(120))
    title: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(Text)
    controls: Mapped[list[str]]
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[Any] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    tsv: Mapped[Any] = mapped_column(
        TSVECTOR, Computed("to_tsvector('english', title || ' ' || content)", persisted=True)
    )


class EvaluationRun(IdMixin, CreatedMixin, Base):
    __tablename__ = "evaluation_runs"
    status: Mapped[str] = mapped_column(String(16), default=JobStatus.QUEUED)
    provider: Mapped[str | None] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(120))
    is_mock: Mapped[bool] = mapped_column(Boolean, default=False)
    include_ai: Mapped[bool] = mapped_column(Boolean, default=False)
    dataset: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    progress: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    results: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    requested_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    finished_at: Mapped[datetime | None]

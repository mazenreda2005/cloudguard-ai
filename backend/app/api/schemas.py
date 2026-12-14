"""Request and response bodies."""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models import Role

Email = Annotated[
    str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")
]
Password = Annotated[str, StringConstraints(min_length=12, max_length=200)]


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- requests ---------------------------------------------------------------


class LoginIn(BaseModel):
    email: Email
    password: Annotated[str, StringConstraints(max_length=200)]


class UserIn(BaseModel):
    email: Email
    password: Password
    role: Role


class UserPatch(BaseModel):
    role: Role | None = None
    is_active: bool | None = None
    password: Password | None = None


class FixRequest(BaseModel):
    issue_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)


class ReviewIn(BaseModel):
    diff_sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""


class ApplyIn(BaseModel):
    remediation_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)


class EvaluationIn(BaseModel):
    include_ai: bool = False


# --- responses --------------------------------------------------------------


class UserOut(Out):
    id: uuid.UUID
    email: str
    role: str
    is_active: bool
    created_at: datetime


class ToolRunOut(Out):
    tool: str
    version: str
    ok: bool
    finding_count: int
    duration_ms: int
    error: str | None


class ScanOut(Out):
    id: uuid.UUID
    project_id: uuid.UUID
    project_name: str
    snapshot_id: uuid.UUID
    snapshot_kind: str
    status: str
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    ai_review_status: str | None
    ai_review_error: str | None
    severity_counts: dict[str, int]


class IssueOut(Out):
    id: uuid.UUID
    scan_id: uuid.UUID
    control_id: str | None
    title: str
    severity: str
    category: str
    file_path: str
    resource: str
    start_line: int
    end_line: int
    tools: list[str]


class ScanDetailOut(ScanOut):
    is_current: bool
    tool_runs: list[ToolRunOut]
    issues: list[IssueOut]


class SnapshotOut(Out):
    id: uuid.UUID
    kind: str
    parent_id: uuid.UUID | None
    created_at: datetime
    has_comparison: bool


class ProjectOut(Out):
    id: uuid.UUID
    name: str
    description: str
    created_at: datetime
    current_snapshot_id: uuid.UUID | None
    latest_scan: ScanOut | None


class ProjectDetailOut(ProjectOut):
    snapshots: list[SnapshotOut]
    scans: list[ScanOut]


class ProjectCreatedOut(BaseModel):
    project_id: uuid.UUID
    scan_id: uuid.UUID


class FileOut(Out):
    path: str
    size: int
    sha256: str
    content: str


class FindingOut(Out):
    tool: str
    rule_id: str
    title: str
    description: str
    severity: str
    start_line: int
    end_line: int
    guideline_url: str | None
    is_mock: bool


class AnalysisOut(Out):
    id: uuid.UUID
    status: str
    provider: str
    model: str
    is_mock: bool
    result: dict[str, Any] | None
    sources: list[dict[str, Any]]
    input_tokens: int
    output_tokens: int
    error: str | None
    created_at: datetime


class RemediationOut(Out):
    id: uuid.UUID
    project_id: uuid.UUID
    project_name: str
    scan_id: uuid.UUID
    status: str
    provider: str
    model: str
    is_mock: bool
    summary: str
    error: str | None
    created_at: datetime
    requested_by: str
    reviewed_by: str | None
    reviewed_at: datetime | None
    applied_snapshot_id: uuid.UUID | None
    issues: list[IssueOut]


class RemediationDetailOut(RemediationOut):
    rationale: str
    side_effects: str
    diff: str
    diff_sha256: str | None
    guardrail_errors: list[str]
    sources: list[dict[str, Any]]
    review_note: str
    verification: dict[str, Any] | None
    input_tokens: int
    output_tokens: int


class CodeOut(BaseModel):
    """An excerpt around the finding."""

    start_line: int
    lines: list[str]


class IssueDetailOut(IssueOut):
    project_id: uuid.UUID
    project_name: str
    is_current: bool
    code: CodeOut
    findings: list[FindingOut]
    analyses: list[AnalysisOut]
    remediations: list[RemediationOut]


class EvaluationOut(Out):
    id: uuid.UUID
    status: str
    provider: str | None
    model: str | None
    is_mock: bool
    include_ai: bool
    dataset: dict[str, Any]
    progress: dict[str, Any]
    error: str | None
    created_at: datetime
    finished_at: datetime | None


class EvaluationDetailOut(EvaluationOut):
    results: dict[str, Any] | None


class AuditOut(Out):
    id: int
    created_at: datetime
    actor: str
    action: str
    entity_type: str
    entity_id: str
    project_id: str | None
    detail: dict[str, Any]
    hash: str


class AuditPage(BaseModel):
    items: list[AuditOut]
    next_before: int | None


class AuditVerifyOut(BaseModel):
    ok: bool
    checked: int
    broken_at: int | None


class OverviewOut(BaseModel):
    projects: int
    scans: int
    open_issues: dict[str, int]
    by_category: list[dict[str, Any]]
    by_tool: list[dict[str, Any]]
    remediations: dict[str, int]
    recent_scans: list[ScanOut]
    projects_at_risk: list[dict[str, Any]]


class WorkerOut(BaseModel):
    queue: str
    online: bool
    seen_at: datetime | None
    info: dict[str, Any]


class SystemOut(BaseModel):
    environment: str
    llm_provider: str
    llm_is_mock: bool
    llm_tokens_last_day: int
    llm_daily_token_limit: int
    storage_backend: str
    aws_region: str
    require_four_eyes: bool
    queued_jobs: dict[str, int]
    workers: list[WorkerOut]


class ExportOut(BaseModel):
    backend: Literal["local", "s3"]
    locations: list[str]

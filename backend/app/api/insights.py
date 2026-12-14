"""Overview, evaluations, audit trail and system status."""

import uuid
from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import distinct_on

from app.api import views
from app.api.deps import Analyst, Reviewer, SessionDep, SettingsDep, Viewer, get_or_404
from app.api.schemas import (
    AuditOut,
    AuditPage,
    AuditVerifyOut,
    EvaluationDetailOut,
    EvaluationIn,
    EvaluationOut,
    OverviewOut,
    SystemOut,
    WorkerOut,
)
from app.models import (
    AuditEntry,
    EvaluationRun,
    Issue,
    Job,
    JobStatus,
    LlmUsage,
    Project,
    Remediation,
    Scan,
    Severity,
    WorkerHeartbeat,
    utcnow,
)
from app.services import audit, jobs
from app.services.remediation import FINISHED

router = APIRouter(tags=["insights"])
_ONLINE_WITHIN = timedelta(seconds=60)


@router.get("/health")
def health(session: SessionDep) -> dict[str, str]:
    session.execute(text("SELECT 1"))
    return {"status": "ok"}


@router.get("/overview", response_model=OverviewOut)
def overview(session: SessionDep, _: Viewer) -> OverviewOut:
    """Statistics over the latest finished scan of each project's current version."""
    current = session.execute(
        select(Scan.id, Project.id, Project.name)
        .join(Project, Project.current_snapshot_id == Scan.snapshot_id)
        .where(Scan.status.in_(FINISHED))
        .ext(distinct_on(Project.id))
        .order_by(Project.id, Scan.finished_at.desc())
    ).all()
    counts = views.severity_counts(session, [row[0] for row in current])
    ids = list(counts)
    by_category = session.execute(
        select(Issue.category, func.count())
        .where(Issue.scan_id.in_(ids))
        .group_by(Issue.category)
        .order_by(func.count().desc(), Issue.category)
    )
    tools = select(func.unnest(Issue.tools).label("tool")).where(Issue.scan_id.in_(ids)).subquery()
    by_tool = session.execute(select(tools.c.tool, func.count()).group_by(tools.c.tool).order_by(tools.c.tool))
    at_risk: list[dict[str, Any]] = [
        {"project_id": project_id, "name": name, "severity_counts": counts[scan_id]}
        for scan_id, project_id, name in current
        if any(counts[scan_id].values())
    ]
    at_risk.sort(key=lambda r: [-r["severity_counts"][s.value] for s in Severity])
    recent = session.scalars(select(Scan).order_by(Scan.created_at.desc()).limit(8)).all()
    statuses = session.execute(select(Remediation.status, func.count()).group_by(Remediation.status))
    return OverviewOut(
        projects=session.scalar(select(func.count()).select_from(Project)) or 0,
        scans=session.scalar(select(func.count()).select_from(Scan)) or 0,
        open_issues={s.value: sum(c[s.value] for c in counts.values()) for s in Severity},
        by_category=[{"category": c, "count": n} for c, n in by_category],
        by_tool=[{"tool": t, "count": n} for t, n in by_tool],
        remediations=dict(statuses.all()),
        recent_scans=views.scan_list(session, recent),
        projects_at_risk=at_risk[:8],
    )


@router.get("/evaluations", response_model=list[EvaluationOut])
def list_evaluations(session: SessionDep, _: Viewer) -> list[EvaluationRun]:
    return list(session.scalars(select(EvaluationRun).order_by(EvaluationRun.created_at.desc()).limit(50)))


@router.post("/evaluations", response_model=EvaluationOut, status_code=202)
def start_evaluation(body: EvaluationIn, session: SessionDep, settings: SettingsDep, user: Analyst) -> EvaluationRun:
    session.execute(text("LOCK TABLE evaluation_runs IN SHARE ROW EXCLUSIVE MODE"))
    running = select(EvaluationRun.id).where(EvaluationRun.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]))
    if session.scalar(running.limit(1)):
        raise HTTPException(409, "An evaluation is already running.")
    run = EvaluationRun(
        requested_by=user.id, include_ai=body.include_ai, provider=settings.llm_provider if body.include_ai else None,
        is_mock=body.include_ai and settings.llm_provider == "mock",
    )  # fmt: skip
    session.add(run)
    session.flush()
    jobs.enqueue(session, jobs.EVALUATION_QUEUE, "evaluate", {"evaluation_id": str(run.id)})
    audit.record(
        session, actor=user.email, action="evaluation.requested", entity_type="evaluation", entity_id=run.id,
        detail={"include_ai": run.include_ai, "provider": run.provider},
    )  # fmt: skip
    return run


@router.get("/evaluations/{run_id}", response_model=EvaluationDetailOut)
def get_evaluation(run_id: uuid.UUID, session: SessionDep, _: Viewer) -> EvaluationRun:
    return get_or_404(session, EvaluationRun, run_id)


@router.get("/audit", response_model=AuditPage)
def list_audit(
    session: SessionDep,
    _: Viewer,
    before: Annotated[int | None, Query(ge=1)] = None,
    project_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> AuditPage:
    query = select(AuditEntry).order_by(AuditEntry.id.desc()).limit(limit + 1)
    if before:
        query = query.where(AuditEntry.id < before)
    if project_id:
        query = query.where(AuditEntry.project_id == str(project_id))
    rows = session.scalars(query).all()
    items = [AuditOut.model_validate(r) for r in rows[:limit]]
    return AuditPage(items=items, next_before=items[-1].id if len(rows) > limit else None)


@router.get("/audit/verify", response_model=AuditVerifyOut)
def verify_audit(session: SessionDep, _: Reviewer) -> AuditVerifyOut:
    checked, broken = audit.verify_chain(session)
    return AuditVerifyOut(ok=broken is None, checked=checked, broken_at=broken)


@router.get("/system", response_model=SystemOut)
def system(session: SessionDep, settings: SettingsDep, _: Viewer) -> SystemOut:
    beats = {b.queue: b for b in session.scalars(select(WorkerHeartbeat))}
    workers = []
    for queue in (jobs.SCAN_QUEUE, jobs.AI_QUEUE):
        beat = beats.get(queue)
        online = beat is not None and beat.seen_at > utcnow() - _ONLINE_WITHIN
        workers.append(
            WorkerOut(
                queue=queue, online=online, seen_at=beat.seen_at if beat else None, info=beat.info if beat else {}
            )
        )
    queued = session.execute(select(Job.queue, func.count()).where(Job.status == JobStatus.QUEUED).group_by(Job.queue))
    tokens = session.scalar(
        select(func.sum(LlmUsage.input_tokens + LlmUsage.output_tokens)).where(
            LlmUsage.created_at > utcnow() - timedelta(days=1)
        )
    )
    return SystemOut(
        environment=settings.app_env,
        llm_provider=settings.llm_provider,
        llm_is_mock=settings.llm_provider == "mock",
        llm_tokens_last_day=tokens or 0,
        llm_daily_token_limit=settings.llm_daily_token_limit,
        storage_backend=settings.storage_backend,
        aws_region=settings.aws_region,
        require_four_eyes=settings.require_four_eyes,
        queued_jobs=dict(queued.all()),
        workers=workers,
    )

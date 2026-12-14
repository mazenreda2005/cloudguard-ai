"""Issues, AI explanations and remediations."""

import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from app.api import views
from app.api.deps import Analyst, Reviewer, SessionDep, SettingsDep, Viewer, get_or_404
from app.api.schemas import AnalysisOut, FixRequest, IssueDetailOut, RemediationDetailOut, RemediationOut, ReviewIn
from app.models import Analysis, Issue, JobStatus, Remediation, RemediationStatus, User
from app.services import audit, jobs, remediation

router = APIRouter(tags=["issues"])


@router.get("/issues/{issue_id}", response_model=IssueDetailOut)
def get_issue(issue_id: uuid.UUID, session: SessionDep, _: Viewer) -> IssueDetailOut:
    return views.issue_detail(get_or_404(session, Issue, issue_id))


@router.post("/issues/{issue_id}/analyze", response_model=AnalysisOut, status_code=202)
def analyze(issue_id: uuid.UUID, session: SessionDep, settings: SettingsDep, user: Analyst) -> Analysis:
    issue = get_or_404(session, Issue, issue_id, with_for_update=True)
    if any(a.status in (JobStatus.QUEUED, JobStatus.RUNNING) for a in issue.analyses):
        raise HTTPException(409, "An explanation is already being prepared.")
    analysis = Analysis(issue_id=issue.id, provider=settings.llm_provider, is_mock=settings.llm_provider == "mock")
    session.add(analysis)
    session.flush()
    jobs.enqueue(session, jobs.AI_QUEUE, "analyze", {"analysis_id": str(analysis.id)})
    audit.record(
        session, actor=user.email, action="issue.analysis_requested", entity_type="issue", entity_id=issue.id,
        project_id=issue.scan.project_id, detail={"title": issue.title, "provider": settings.llm_provider},
    )  # fmt: skip
    return analysis


@router.get("/remediations", response_model=list[RemediationOut])
def list_remediations(
    session: SessionDep,
    _: Viewer,
    project_id: uuid.UUID | None = None,
    status: Annotated[RemediationStatus | None, Query()] = None,
) -> list[RemediationOut]:
    query = select(Remediation).order_by(Remediation.created_at.desc()).limit(200)
    if project_id:
        query = query.where(Remediation.project_id == project_id)
    if status:
        query = query.where(Remediation.status == status)
    return [views.remediation_view(r) for r in session.scalars(query)]


@router.post("/remediations", response_model=list[RemediationOut], status_code=202)
def request_fixes(body: FixRequest, session: SessionDep, settings: SettingsDep, user: Analyst) -> list[RemediationOut]:
    ids = set(body.issue_ids)
    issues = session.scalars(select(Issue).where(Issue.id.in_(ids)).with_for_update()).all()
    if len(issues) != len(ids):
        raise HTTPException(404, "One of the selected issues does not exist.")
    provider = settings.llm_provider
    created = remediation.request_fixes(session, issues, user, provider, provider == "mock")
    return [views.remediation_view(r) for r in created]


@router.get("/remediations/{remediation_id}", response_model=RemediationDetailOut)
def get_remediation(remediation_id: uuid.UUID, session: SessionDep, _: Viewer) -> RemediationDetailOut:
    return views.remediation_detail(get_or_404(session, Remediation, remediation_id))


def _decide(
    remediation_id: uuid.UUID, body: ReviewIn, session: SessionDep, settings: SettingsDep, user: User, approve: bool
) -> RemediationDetailOut:
    get_or_404(session, Remediation, remediation_id)
    result = remediation.review(
        session, remediation_id, user, approve=approve, diff_sha256=body.diff_sha256, note=body.note, settings=settings
    )
    session.flush()
    session.refresh(result, ["reviewer"])
    return views.remediation_detail(result)


@router.post("/remediations/{remediation_id}/approve", response_model=RemediationDetailOut)
def approve(
    remediation_id: uuid.UUID, body: ReviewIn, session: SessionDep, settings: SettingsDep, user: Reviewer
) -> RemediationDetailOut:
    return _decide(remediation_id, body, session, settings, user, True)


@router.post("/remediations/{remediation_id}/reject", response_model=RemediationDetailOut)
def reject(
    remediation_id: uuid.UUID, body: ReviewIn, session: SessionDep, settings: SettingsDep, user: Reviewer
) -> RemediationDetailOut:
    return _decide(remediation_id, body, session, settings, user, False)

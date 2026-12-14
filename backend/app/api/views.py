"""Build response objects from database rows."""

import uuid
from collections.abc import Iterable, Sequence

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app.api.schemas import (
    CodeOut,
    IssueDetailOut,
    IssueOut,
    ProjectDetailOut,
    ProjectOut,
    RemediationDetailOut,
    RemediationOut,
    ScanDetailOut,
    ScanOut,
    SnapshotOut,
)
from app.models import Issue, Project, Remediation, Scan, Severity

_CONTEXT_LINES = 4
_MAX_CODE_LINES = 80


def severity_counts(session: Session, scan_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, dict[str, int]]:
    ids = list(scan_ids)
    counts = {i: dict.fromkeys((s.value for s in Severity), 0) for i in ids}
    rows = session.execute(
        select(Issue.scan_id, Issue.severity, func.count())
        .where(Issue.scan_id.in_(ids))
        .group_by(Issue.scan_id, Issue.severity)
    )
    for scan_id, severity, count in rows:
        counts[scan_id][severity] = count
    return counts


def _scan_fields(scan: Scan, counts: dict[str, int]) -> dict[str, object]:
    names = ScanOut.model_fields.keys() - {"project_name", "snapshot_kind", "severity_counts"}
    return {name: getattr(scan, name) for name in names} | {
        "project_name": scan.project.name,
        "snapshot_kind": scan.snapshot.kind,
        "severity_counts": counts,
    }


def scan_list(session: Session, scans: Sequence[Scan]) -> list[ScanOut]:
    counts = severity_counts(session, (s.id for s in scans))
    return [ScanOut.model_validate(_scan_fields(s, counts[s.id])) for s in scans]


def scan_detail(session: Session, scan: Scan) -> ScanDetailOut:
    fields = _scan_fields(scan, severity_counts(session, [scan.id])[scan.id])
    issues = sorted(scan.issues, key=lambda i: (Severity(i.severity).rank, i.file_path, i.start_line, i.title))
    return ScanDetailOut.model_validate(
        fields
        | {
            "is_current": scan.project.current_snapshot_id == scan.snapshot_id,
            "tool_runs": scan.tool_runs,
            "issues": issues,
        }
    )


def _latest_scans(session: Session, project_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, ScanOut]:
    scans = session.scalars(
        select(Scan)
        .where(Scan.project_id.in_(list(project_ids)))
        .ext(distinct_on(Scan.project_id))
        .order_by(Scan.project_id, Scan.created_at.desc())
    ).all()
    return {s.project_id: s for s in scan_list(session, scans)}


def _project_fields(project: Project, latest: ScanOut | None) -> dict[str, object]:
    names = ProjectOut.model_fields.keys() - {"latest_scan"}
    return {name: getattr(project, name) for name in names} | {"latest_scan": latest}


def project_list(session: Session, projects: Sequence[Project]) -> list[ProjectOut]:
    latest = _latest_scans(session, (p.id for p in projects))
    return [ProjectOut.model_validate(_project_fields(p, latest.get(p.id))) for p in projects]


def project_detail(session: Session, project: Project) -> ProjectDetailOut:
    scans = session.scalars(
        select(Scan).where(Scan.project_id == project.id).order_by(Scan.created_at.desc()).limit(100)
    ).all()
    views = scan_list(session, scans)
    snapshots = [
        SnapshotOut(
            id=s.id, kind=s.kind, parent_id=s.parent_id, created_at=s.created_at,
            has_comparison=s.comparison is not None,
        )
        for s in project.snapshots
    ]  # fmt: skip
    fields = _project_fields(project, views[0] if views else None)
    return ProjectDetailOut.model_validate(fields | {"snapshots": snapshots, "scans": views})


def _remediation_fields(r: Remediation) -> dict[str, object]:
    special = {"project_name", "requested_by", "reviewed_by"}
    names = RemediationOut.model_fields.keys() - special
    return {name: getattr(r, name) for name in names} | {
        "project_name": r.project.name,
        "requested_by": r.requester.email,
        "reviewed_by": r.reviewer.email if r.reviewer else None,
    }


def remediation_view(r: Remediation) -> RemediationOut:
    return RemediationOut.model_validate(_remediation_fields(r))


def remediation_detail(r: Remediation) -> RemediationDetailOut:
    extra = RemediationDetailOut.model_fields.keys() - RemediationOut.model_fields.keys()
    return RemediationDetailOut.model_validate(_remediation_fields(r) | {n: getattr(r, n) for n in extra})


def issue_detail(issue: Issue) -> IssueDetailOut:
    scan = issue.scan
    content = next((f.content for f in scan.snapshot.files if f.path == issue.file_path), "")
    lines = content.splitlines()
    start = max(issue.start_line - _CONTEXT_LINES, 1)
    end = min(issue.end_line + _CONTEXT_LINES, len(lines), start + _MAX_CODE_LINES - 1)
    fields = {name: getattr(issue, name) for name in IssueOut.model_fields}
    return IssueDetailOut.model_validate(
        fields
        | {
            "project_id": scan.project_id,
            "project_name": scan.project.name,
            "is_current": scan.project.current_snapshot_id == scan.snapshot_id,
            "code": CodeOut(start_line=start, lines=lines[start - 1 : end]),
            "findings": issue.findings,
            "analyses": issue.analyses,
            "remediations": [remediation_view(r) for r in issue.remediations],
        }
    )

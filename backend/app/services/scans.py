"""Create snapshots, queue scans and store their results."""

import uuid
from collections.abc import Mapping

from sqlalchemy.orm import Session

from app.iac.blocks import BlockIndex
from app.models import (
    Finding,
    Issue,
    Project,
    Scan,
    ScannerRun,
    ScanStatus,
    Snapshot,
    SnapshotFile,
    SnapshotKind,
    utcnow,
)
from app.scanners.base import RawFinding, ToolRun
from app.scanners.normalize import IssueGroup, group_findings
from app.security import sha256_hex
from app.services import audit, jobs


def create_snapshot(
    session: Session, project: Project, files: Mapping[str, str], kind: SnapshotKind, parent_id: uuid.UUID | None = None
) -> Snapshot:
    """Store a new file set and make it the project's current one."""
    snapshot = Snapshot(project_id=project.id, kind=kind, parent_id=parent_id)
    snapshot.files = [
        SnapshotFile(path=path, sha256=sha256_hex(text), size=len(text.encode()), content=text)
        for path, text in files.items()
    ]
    session.add(snapshot)
    session.flush()
    project.current_snapshot_id = snapshot.id
    return snapshot


def snapshot_files(snapshot: Snapshot) -> dict[str, str]:
    return {f.path: f.content for f in snapshot.files}


def queue_scan(session: Session, snapshot: Snapshot, actor: str) -> Scan:
    scan = Scan(project_id=snapshot.project_id, snapshot_id=snapshot.id)
    session.add(scan)
    session.flush()
    jobs.enqueue(session, jobs.SCAN_QUEUE, "scan", {"scan_id": str(scan.id)})
    audit.record(
        session, actor=actor, action="scan.requested", entity_type="scan", entity_id=scan.id,
        project_id=snapshot.project_id, detail={"snapshot_id": snapshot.id, "kind": snapshot.kind},
    )  # fmt: skip
    return scan


def to_issue(group: IssueGroup, scan_id: uuid.UUID) -> Issue:
    issue = Issue(
        scan_id=scan_id, issue_key=group.key, control_id=group.control_id, title=group.title,
        severity=group.severity, category=group.category, file_path=group.file_path, resource=group.resource[:300],
        start_line=group.start_line, end_line=group.end_line, tools=group.tools,
    )  # fmt: skip
    issue.findings = [to_finding(f) for f in group.findings]
    return issue


def to_finding(f: RawFinding) -> Finding:
    return Finding(
        tool=f.tool, rule_id=f.rule_id, title=f.title, description=f.description, severity=f.severity,
        start_line=f.start_line, end_line=f.end_line, guideline_url=f.guideline_url, is_mock=f.is_mock,
    )  # fmt: skip


def store_scan_result(session: Session, scan: Scan, findings: list[RawFinding], runs: list[ToolRun]) -> None:
    groups = group_findings(findings, BlockIndex(snapshot_files(scan.snapshot)))
    session.add_all(to_issue(group, scan.id) for group in groups)
    session.add_all(
        ScannerRun(
            scan_id=scan.id, tool=r.tool, version=r.version, ok=r.ok, finding_count=r.finding_count,
            duration_ms=r.duration_ms, error=r.error,
        )
        for r in runs
    )  # fmt: skip
    failed = [r.tool for r in runs if not r.ok]
    if len(failed) == len(runs):
        scan.status, scan.error = ScanStatus.FAILED, "Every scanner failed."
    elif failed:
        scan.status, scan.error = ScanStatus.PARTIAL, f"No result from: {', '.join(failed)}."
    else:
        scan.status = ScanStatus.COMPLETED
    scan.finished_at = utcnow()
    session.flush()
    audit.record(
        session, actor=audit.SYSTEM, action="scan.finished", entity_type="scan", entity_id=scan.id,
        project_id=scan.project_id,
        detail={"status": scan.status, "issues": len(groups), "tools": {r.tool: r.version for r in runs}},
    )  # fmt: skip

"""Remediation lifecycle: request, generate, review, apply, verify, revert."""

import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.schemas import Edit
from app.config import Settings
from app.models import (
    Issue,
    Project,
    Remediation,
    RemediationStatus,
    Scan,
    ScanStatus,
    Snapshot,
    SnapshotKind,
    User,
    utcnow,
)
from app.security import sha256_hex
from app.services import audit, jobs
from app.services.ai_tasks import FixOutcome, to_sources
from app.services.compare import attributable, build_report
from app.services.patching import build_patch, touched_resources
from app.services.scans import create_snapshot, queue_scan, snapshot_files

FINISHED = (ScanStatus.COMPLETED, ScanStatus.PARTIAL)


class WorkflowError(ValueError):
    """The action is not possible in the current state. The message is safe to show."""


def latest_finished_scan(session: Session, snapshot_id: uuid.UUID) -> Scan | None:
    return session.scalar(
        select(Scan)
        .where(Scan.snapshot_id == snapshot_id, Scan.status.in_(FINISHED))
        .order_by(Scan.finished_at.desc())
        .limit(1)
    )


def request_fixes(
    session: Session, issues: Sequence[Issue], user: User, provider: str, is_mock: bool
) -> list[Remediation]:
    """Queue one proposal per file, so each review covers one coherent diff."""
    if len({issue.scan_id for issue in issues}) != 1:
        raise WorkflowError("Select issues from one scan.")
    scan = issues[0].scan
    project = session.get_one(Project, scan.project_id)
    if scan.snapshot_id != project.current_snapshot_id:
        raise WorkflowError("This scan is of an older version. Open the latest scan to request fixes.")
    open_states = {RemediationStatus.GENERATING, RemediationStatus.PROPOSED, RemediationStatus.APPROVED}
    if busy := next((i for i in issues if any(r.status in open_states for r in i.remediations)), None):
        raise WorkflowError(f"“{busy.title}” already has an open fix. Review that one first.")
    by_file: dict[str, list[Issue]] = defaultdict(list)
    for issue in issues:
        by_file[issue.file_path].append(issue)
    created = []
    for path, members in sorted(by_file.items()):
        remediation = Remediation(
            project_id=project.id, scan_id=scan.id, snapshot_id=scan.snapshot_id, provider=provider,
            is_mock=is_mock, requested_by=user.id, issues=members,
        )  # fmt: skip
        session.add(remediation)
        session.flush()
        jobs.enqueue(session, jobs.AI_QUEUE, "fix", {"remediation_id": str(remediation.id)})
        audit.record(
            session, actor=user.email, action="remediation.requested", entity_type="remediation",
            entity_id=remediation.id, project_id=project.id,
            detail={"file": path, "issues": [i.title for i in members], "provider": provider, "mock": is_mock},
        )  # fmt: skip
        created.append(remediation)
    return created


def store_proposal(session: Session, remediation: Remediation, outcome: FixOutcome) -> None:
    proposal, patch = outcome.proposal, outcome.patch
    remediation.model = outcome.model
    remediation.summary, remediation.rationale = proposal.summary, proposal.rationale
    remediation.side_effects = proposal.side_effects
    remediation.edits = [edit.model_dump() for edit in proposal.edits]
    remediation.sources = to_sources(outcome.passages)
    remediation.input_tokens, remediation.output_tokens = outcome.input_tokens, outcome.output_tokens
    if not proposal.can_fix:
        remediation.status = RemediationStatus.FAILED
        remediation.error = "No safe automatic fix: the change needs information that is not in the code."
    else:
        remediation.diff, remediation.guardrail_errors = patch.diff, patch.errors
        remediation.diff_sha256 = sha256_hex(patch.diff)
        remediation.status = RemediationStatus.BLOCKED if patch.errors else RemediationStatus.PROPOSED
    audit.record(
        session, actor=audit.SYSTEM, action="remediation.generated", entity_type="remediation",
        entity_id=remediation.id, project_id=remediation.project_id,
        detail={
            "status": remediation.status, "model": outcome.model, "attempts": outcome.attempts,
            "diff_sha256": remediation.diff_sha256, "guardrails": patch.errors,
        },
    )  # fmt: skip


def _locked(session: Session, remediation_id: uuid.UUID) -> Remediation:
    remediation = session.get(Remediation, remediation_id, with_for_update=True, populate_existing=True)
    if remediation is None:
        raise WorkflowError("This fix no longer exists.")
    return remediation


def review(
    session: Session, remediation_id: uuid.UUID, user: User, *, approve: bool, diff_sha256: str, note: str,
    settings: Settings,
) -> Remediation:  # fmt: skip
    """Record a decision on exactly the diff the reviewer was shown."""
    remediation = _locked(session, remediation_id)
    if remediation.status != RemediationStatus.PROPOSED:
        raise WorkflowError(f"This fix is {remediation.status} and cannot be reviewed.")
    if diff_sha256 != remediation.diff_sha256 or sha256_hex(remediation.diff) != remediation.diff_sha256:
        raise WorkflowError("The diff changed since you opened it. Reload the page and review it again.")
    if approve and settings.require_four_eyes and remediation.requested_by == user.id:
        raise WorkflowError("A different person must approve a fix you requested.")
    remediation.status = RemediationStatus.APPROVED if approve else RemediationStatus.REJECTED
    remediation.reviewed_by, remediation.reviewed_at, remediation.review_note = user.id, utcnow(), note
    audit.record(
        session, actor=user.email, action=f"remediation.{remediation.status}", entity_type="remediation",
        entity_id=remediation.id, project_id=remediation.project_id,
        detail={"diff_sha256": diff_sha256, "note": note},
    )  # fmt: skip
    return remediation


def _changed_lines(diff: str) -> list[str]:
    return [line for line in diff.splitlines() if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))]


def apply_approved(session: Session, project_id: uuid.UUID, remediation_ids: Iterable[uuid.UUID], user: User) -> Scan:
    """Create a new working copy with the approved edits and queue its verification scan."""
    project = session.get_one(Project, project_id, with_for_update=True)
    if project.current_snapshot_id is None:
        raise WorkflowError("This project has no files.")
    base = session.get_one(Snapshot, project.current_snapshot_id)
    if latest_finished_scan(session, base.id) is None:
        raise WorkflowError("Wait for the current scan to finish before applying fixes.")
    remediations = [_locked(session, i) for i in sorted(set(remediation_ids))]
    if not remediations:
        raise WorkflowError("Select at least one approved fix.")
    files = snapshot_files(base)
    for remediation in remediations:
        label = f"“{remediation.summary[:80]}”"
        if remediation.project_id != project.id:
            raise WorkflowError("A selected fix belongs to another project.")
        if remediation.status != RemediationStatus.APPROVED or remediation.reviewed_by is None:
            raise WorkflowError("Only approved fixes can be applied.")
        if sha256_hex(remediation.diff) != remediation.diff_sha256:
            raise WorkflowError("The stored diff does not match the approved one, so it was not applied.")
        patch = build_patch(files, [Edit.model_validate(edit) for edit in remediation.edits])
        if patch.errors:
            raise WorkflowError(f"{label} no longer applies: {patch.errors[0]}")
        if _changed_lines(patch.diff) != _changed_lines(remediation.diff):
            raise WorkflowError(f"{label} would now change different lines. Request a new fix.")
        files = patch.files
    snapshot = create_snapshot(session, project, files, SnapshotKind.WORKING, parent_id=base.id)
    for remediation in remediations:
        remediation.status, remediation.applied_snapshot_id = RemediationStatus.APPLIED, snapshot.id
        audit.record(
            session, actor=user.email, action="remediation.applied", entity_type="remediation",
            entity_id=remediation.id, project_id=project.id,
            detail={"snapshot_id": snapshot.id, "diff_sha256": remediation.diff_sha256},
        )  # fmt: skip
    return queue_scan(session, snapshot, user.email)


def verify(session: Session, scan: Scan) -> None:
    """After a verification scan, record what changed and the outcome of each applied fix."""
    snapshot = scan.snapshot
    if snapshot.kind != SnapshotKind.WORKING or snapshot.parent_id is None or scan.status not in FINISHED:
        return
    baseline = latest_finished_scan(session, snapshot.parent_id)
    if baseline is None:
        return
    before = list(session.scalars(select(Issue).where(Issue.scan_id == baseline.id)))
    after = list(session.scalars(select(Issue).where(Issue.scan_id == scan.id)))
    session.refresh(scan, ["tool_runs"])
    working_tools = [run.tool for run in scan.tool_runs if run.ok]
    baseline_tools = [run.tool for run in baseline.tool_runs if run.ok]
    result, report = build_report(before, after, baseline_tools, working_tools, baseline.id, scan.id)
    snapshot.comparison = report

    parent_files = snapshot_files(session.get_one(Snapshot, snapshot.parent_id))
    new_issues = [i for i in after if i.issue_key in result.regressions]
    applied = session.scalars(select(Remediation).where(Remediation.applied_snapshot_id == snapshot.id)).all()
    for remediation in applied:
        patch = build_patch(parent_files, [Edit.model_validate(e) for e in remediation.edits])
        touched = touched_resources(parent_files, patch.files)
        regressions = [i for i in new_issues if attributable(i, touched)]
        targets = {i.issue_key: i.title for i in remediation.issues}
        fixed = [title for key, title in targets.items() if key in result.fixed]
        if regressions:
            status = RemediationStatus.REGRESSED
        elif len(fixed) == len(targets):
            status = RemediationStatus.VERIFIED
        else:
            status = RemediationStatus.UNRESOLVED
        remediation.status = status
        remediation.verification = {
            "scan_id": str(scan.id),
            "fixed": fixed,
            "not_fixed": [title for key, title in targets.items() if key in result.unresolved],
            # Reported only by the AI review, or by a scanner that failed this time: no scanner can confirm it.
            "unverified": [t for key, t in targets.items() if key not in result.fixed | result.unresolved],
            "regressions": [{"title": i.title, "severity": i.severity, "resource": i.resource} for i in regressions],
            "tools": working_tools,
        }
        audit.record(
            session, actor=audit.SYSTEM, action=f"remediation.{status}", entity_type="remediation",
            entity_id=remediation.id, project_id=remediation.project_id, detail=remediation.verification,
        )  # fmt: skip


def revert(session: Session, project_id: uuid.UUID, user: User) -> Project:
    """Point the project back at the previous version. Nothing is deleted."""
    project = session.get_one(Project, project_id, with_for_update=True)
    current = session.get(Snapshot, project.current_snapshot_id) if project.current_snapshot_id else None
    if current is None or current.parent_id is None:
        raise WorkflowError("The original version is already current.")
    project.current_snapshot_id = current.parent_id
    audit.record(
        session, actor=user.email, action="project.reverted", entity_type="project", entity_id=project.id,
        project_id=project.id, detail={"from": current.id, "to": current.parent_id},
    )  # fmt: skip
    return project

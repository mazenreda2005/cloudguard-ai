"""Projects, snapshots, scans and reports."""

import io
import re
import uuid
import zipfile
from collections.abc import Sequence
from typing import Annotated, Any, Literal

from fastapi import APIRouter, File, Form, HTTPException, Query, Response, UploadFile
from sqlalchemy import select

from app.api import views
from app.api.deps import Analyst, Reviewer, SessionDep, SettingsDep, Viewer, get_or_404
from app.api.schemas import (
    ApplyIn,
    ExportOut,
    FileOut,
    ProjectCreatedOut,
    ProjectDetailOut,
    ProjectOut,
    ScanDetailOut,
    ScanOut,
)
from app.models import JobStatus, Project, Scan, ScanStatus, Snapshot, SnapshotFile, SnapshotKind, utcnow
from app.services import audit, jobs, remediation, reports
from app.services.ingest import UploadError, ingest
from app.services.patching import unified_diff
from app.services.scans import create_snapshot, queue_scan, snapshot_files
from app.storage.artifacts import StorageError, get_store

router = APIRouter(tags=["projects"])


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "project"


def _download(data: bytes | str, media_type: str, filename: str) -> Response:
    return Response(data, media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def _zip(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, text in files.items():
            archive.writestr(path, text)
    return buffer.getvalue()


def _current_snapshot(session: SessionDep, project: Project) -> Snapshot:
    return get_or_404(session, Snapshot, project.current_snapshot_id or uuid.UUID(int=0))


def _scan_view(session: SessionDep, scan: Scan) -> ScanOut:
    return views.scan_list(session, [scan])[0]


@router.get("/projects", response_model=list[ProjectOut])
def list_projects(session: SessionDep, _: Viewer) -> list[ProjectOut]:
    projects = session.scalars(select(Project).order_by(Project.created_at.desc()).limit(200)).all()
    return views.project_list(session, projects)


@router.post("/projects", response_model=ProjectCreatedOut, status_code=201)
def create_project(
    session: SessionDep,
    settings: SettingsDep,
    user: Analyst,
    name: Annotated[str, Form(min_length=1, max_length=120)],
    files: Annotated[list[UploadFile], File()],
    description: Annotated[str, Form(max_length=2000)] = "",
) -> ProjectCreatedOut:
    """Validate the upload, store it and start the first scan. Uploaded code is never executed."""
    if not name.strip():
        raise HTTPException(422, "Enter a project name.")
    # The middleware has already limited the total request size.
    uploads = [(f.filename or "", f.file.read()) for f in files]
    try:
        contents = ingest(uploads, settings)
    except UploadError as exc:
        raise HTTPException(422, str(exc)) from exc
    project = Project(name=name.strip(), description=description.strip(), created_by=user.id)
    session.add(project)
    session.flush()
    snapshot = create_snapshot(session, project, contents, SnapshotKind.ORIGINAL)
    try:
        # Keep the upload as it arrived, before any scan or fix. If this fails, nothing is saved.

        raw = get_store().put(f"raw/projects/{project.id}/{snapshot.id}.zip", _zip(contents), "application/zip")
    except StorageError as exc:
        raise HTTPException(502, str(exc)) from exc
    audit.record(
        session, actor=user.email, action="project.created", entity_type="project", entity_id=project.id,
        project_id=project.id, detail={"name": project.name, "files": len(contents), "stored_at": raw},
    )  # fmt: skip
    scan = queue_scan(session, snapshot, user.email)
    return ProjectCreatedOut(project_id=project.id, scan_id=scan.id)


@router.get("/projects/{project_id}", response_model=ProjectDetailOut)
def get_project(project_id: uuid.UUID, session: SessionDep, _: Viewer) -> ProjectDetailOut:
    return views.project_detail(session, get_or_404(session, Project, project_id))


@router.post("/projects/{project_id}/scans", response_model=ScanOut, status_code=202)
def rescan(project_id: uuid.UUID, session: SessionDep, user: Analyst) -> ScanOut:
    project = get_or_404(session, Project, project_id, with_for_update=True)
    snapshot = _current_snapshot(session, project)
    active = select(Scan.id).where(
        Scan.snapshot_id == snapshot.id, Scan.status.in_([ScanStatus.QUEUED, ScanStatus.RUNNING])
    )
    if session.scalar(active.limit(1)):
        raise HTTPException(409, "A scan of this version is already in progress.")
    return _scan_view(session, queue_scan(session, snapshot, user.email))


@router.post("/projects/{project_id}/apply", response_model=ScanOut, status_code=202)
def apply_fixes(project_id: uuid.UUID, body: ApplyIn, session: SessionDep, user: Reviewer) -> ScanOut:
    """Copy the files, apply approved fixes to the copy, and scan it. Nothing is deployed."""
    get_or_404(session, Project, project_id)
    return _scan_view(session, remediation.apply_approved(session, project_id, body.remediation_ids, user))


@router.post("/projects/{project_id}/revert", response_model=ProjectDetailOut)
def revert(project_id: uuid.UUID, session: SessionDep, user: Reviewer) -> ProjectDetailOut:
    get_or_404(session, Project, project_id)
    return views.project_detail(session, remediation.revert(session, project_id, user))


@router.get("/projects/{project_id}/report")
def report(
    project_id: uuid.UUID, session: SessionDep, _: Viewer, format: Literal["html", "json", "csv"] = "html"
) -> Response:
    project = get_or_404(session, Project, project_id)
    body, media_type = reports.render(reports.build(session, project), format)
    return _download(body, media_type, f"cloudguard-{_slug(project.name)}.{format}")


@router.post("/projects/{project_id}/exports", response_model=ExportOut, status_code=201)
def export(project_id: uuid.UUID, session: SessionDep, user: Analyst) -> ExportOut:
    """Save the current files and reports to the configured artifact store (local folder or S3)."""
    project = get_or_404(session, Project, project_id)
    snapshot = _current_snapshot(session, project)
    data = reports.build(session, project)
    folder = f"projects/{project.id}/{utcnow():%Y%m%dT%H%M%SZ}"
    # The fixed files are processed data; the reports are results for people.
    artifacts: list[tuple[str, bytes, str]] = [
        (f"processed/{folder}/files.zip", _zip(snapshot_files(snapshot)), "application/zip")
    ]
    for kind in ("html", "json"):
        body, media_type = reports.render(data, kind)
        artifacts.append((f"results/{folder}/report.{kind}", body.encode(), media_type))
    try:
        store = get_store()
        locations = [store.put(key, body, media_type) for key, body, media_type in artifacts]

    except StorageError as exc:
        raise HTTPException(502, str(exc)) from exc
    audit.record(
        session, actor=user.email, action="project.exported", entity_type="project", entity_id=project.id,
        project_id=project.id, detail={"backend": store.name, "locations": locations},
    )  # fmt: skip
    return ExportOut(backend="s3" if store.name == "s3" else "local", locations=locations)


@router.get("/snapshots/{snapshot_id}/files", response_model=list[FileOut])
def list_files(snapshot_id: uuid.UUID, session: SessionDep, _: Viewer) -> Sequence[SnapshotFile]:
    return get_or_404(session, Snapshot, snapshot_id).files


@router.get("/snapshots/{snapshot_id}/archive")
def archive(snapshot_id: uuid.UUID, session: SessionDep, _: Viewer) -> Response:
    snapshot = get_or_404(session, Snapshot, snapshot_id)
    name = f"{_slug(snapshot.project.name)}-{snapshot.kind}.zip"
    return _download(_zip(snapshot_files(snapshot)), "application/zip", name)


@router.get("/snapshots/{snapshot_id}/comparison")
def comparison(snapshot_id: uuid.UUID, session: SessionDep, _: Viewer) -> dict[str, Any]:
    snapshot = get_or_404(session, Snapshot, snapshot_id)
    if snapshot.comparison is None:
        raise HTTPException(404, "There is no comparison for this version yet.")
    parent = session.get_one(Snapshot, snapshot.parent_id)
    return snapshot.comparison | {
        "project_id": snapshot.project_id,
        "project_name": snapshot.project.name,
        "diff": unified_diff(snapshot_files(parent), snapshot_files(snapshot)),
    }


@router.get("/scans", response_model=list[ScanOut])
def list_scans(session: SessionDep, _: Viewer, limit: Annotated[int, Query(ge=1, le=200)] = 50) -> list[ScanOut]:
    scans = session.scalars(select(Scan).order_by(Scan.created_at.desc()).limit(limit)).all()
    return views.scan_list(session, scans)


@router.get("/scans/{scan_id}", response_model=ScanDetailOut)
def get_scan(scan_id: uuid.UUID, session: SessionDep, _: Viewer) -> ScanDetailOut:
    return views.scan_detail(session, get_or_404(session, Scan, scan_id))


@router.post("/scans/{scan_id}/ai-review", response_model=ScanOut, status_code=202)
def ai_review(scan_id: uuid.UUID, session: SessionDep, settings: SettingsDep, user: Analyst) -> ScanOut:
    scan = get_or_404(session, Scan, scan_id, with_for_update=True)
    if scan.status not in remediation.FINISHED:
        raise HTTPException(409, "Wait for the scan to finish first.")
    if scan.ai_review_status in (JobStatus.QUEUED, JobStatus.RUNNING, JobStatus.DONE):
        raise HTTPException(409, "An AI review of this scan already exists or is in progress.")
    scan.ai_review_status, scan.ai_review_error = JobStatus.QUEUED, None
    jobs.enqueue(session, jobs.AI_QUEUE, "ai_review", {"scan_id": str(scan.id)})
    audit.record(
        session, actor=user.email, action="scan.ai_review_requested", entity_type="scan", entity_id=scan.id,
        project_id=scan.project_id, detail={"provider": settings.llm_provider},
    )  # fmt: skip
    return _scan_view(session, scan)

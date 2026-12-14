"""PostgreSQL-backed job queue."""

from datetime import timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import Job, JobStatus, utcnow

SCAN_QUEUE = "scan"
AI_QUEUE = "ai"
# An evaluation can take an hour. Its own queue keeps it from holding up explanations and fixes.
EVALUATION_QUEUE = "evaluation"
MAX_ATTEMPTS = 3
# Longer than any single job may run, so a live job is never taken over.
STALE_AFTER = timedelta(hours=2)


def enqueue(session: Session, queue: str, kind: str, payload: dict[str, Any]) -> Job:
    job = Job(queue=queue, kind=kind, payload=payload)
    session.add(job)
    session.flush()
    return job


def claim(session: Session, queue: str) -> Job | None:
    """Take the next job. SKIP LOCKED lets several workers poll without blocking."""
    job = session.scalar(
        select(Job)
        .where(Job.queue == queue, Job.status == JobStatus.QUEUED, Job.run_after <= utcnow())
        .order_by(Job.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if job:
        job.status, job.locked_at, job.attempts = JobStatus.RUNNING, utcnow(), job.attempts + 1
    return job


def release_stale(session: Session, queue: str, *, everything: bool = False) -> int:
    """Requeue jobs whose worker died. At start-up the only worker of a queue releases them all."""
    condition = [Job.queue == queue, Job.status == JobStatus.RUNNING]
    if not everything:
        condition.append(Job.locked_at < utcnow() - STALE_AFTER)
    result = session.execute(update(Job).where(*condition).values(status=JobStatus.QUEUED, run_after=utcnow()))
    return result.rowcount  # type: ignore[attr-defined, no-any-return]


def retry_or_fail(job: Job, error: str, *, retryable: bool) -> bool:
    """Schedule another attempt with backoff. Returns False when the job has finally failed."""
    job.error = error[:1000]
    if retryable and job.attempts < MAX_ATTEMPTS:
        job.status, job.run_after = JobStatus.QUEUED, utcnow() + timedelta(seconds=5 * 2**job.attempts)
        return True
    job.status = JobStatus.FAILED
    return False

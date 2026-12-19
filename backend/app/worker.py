"""Job worker.

--kinds scan  runs scanners. Needs no internet access and no cloud credentials.
--kinds ai    calls the LLM provider and runs evaluations.

Handlers import what they need when they run, because the scan worker image
does not contain the AI dependencies.
"""

import argparse
import json
import logging
import signal
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict
from typing import Any

from app.config import get_settings
from app.db import session_scope
from app.logging_config import configure_logging
from app.models import (
    Analysis,
    EvaluationRun,
    Issue,
    Job,
    JobStatus,
    Remediation,
    RemediationStatus,
    Scan,
    ScanStatus,
    WorkerHeartbeat,
    utcnow,
)
from app.services import audit, jobs
from app.services.scans import snapshot_files, store_scan_result

logger = logging.getLogger("app.worker")
Payload = dict[str, Any]
stop = threading.Event()


# --- scan queue -------------------------------------------------------------


def handle_scan(payload: Payload) -> None:
    from app.scanners.runner import scan_files
    from app.services.remediation import verify

    scan_id = uuid.UUID(payload["scan_id"])
    with session_scope() as session:
        scan = session.get(Scan, scan_id)
        if scan is None or scan.status not in (ScanStatus.QUEUED, ScanStatus.RUNNING):
            return
        scan.status, scan.started_at = ScanStatus.RUNNING, utcnow()
        files = snapshot_files(scan.snapshot)
    findings, runs = scan_files(files)
    with session_scope() as session:
        scan = session.get_one(Scan, scan_id)
        store_scan_result(session, scan, findings, runs)
        verify(session, scan)


def handle_scan_files(payload: Payload) -> Payload:
    """Scan files for the evaluation and return plain results."""
    from app.scanners.runner import scan_files

    findings, runs = scan_files(payload["files"])
    return {"findings": [asdict(f) for f in findings], "runs": [asdict(r) for r in runs]}


# --- ai queue ---------------------------------------------------------------


def _retriever() -> Callable[[str, set[str]], Any]:
    from app.rag.embeddings import get_embedder
    from app.rag.retrieve import retrieve

    def search(query: str, controls: set[str]) -> Any:
        with session_scope() as session:
            return retrieve(session, get_embedder(), query, controls)

    return search


def handle_analyze(payload: Payload) -> None:
    from app.ai.gateway import get_provider
    from app.services.ai_tasks import analyze, to_sources

    analysis_id = uuid.UUID(payload["analysis_id"])
    with session_scope() as session:
        analysis = session.get_one(Analysis, analysis_id)
        analysis.status = JobStatus.RUNNING
        issue = session.get_one(Issue, analysis.issue_id)
        files = snapshot_files(issue.scan.snapshot)
    result, passages = analyze(get_provider(), files, issue, _retriever())
    with session_scope() as session:
        analysis = session.get_one(Analysis, analysis_id)
        analysis.status, analysis.model = JobStatus.DONE, result.model
        analysis.result, analysis.sources = result.value.model_dump(), to_sources(passages)
        analysis.input_tokens, analysis.output_tokens = result.input_tokens, result.output_tokens


def handle_fix(payload: Payload) -> None:
    from app.ai.gateway import get_provider
    from app.services.ai_tasks import propose_fix
    from app.services.remediation import store_proposal

    remediation_id = uuid.UUID(payload["remediation_id"])
    with session_scope() as session:
        remediation = session.get_one(Remediation, remediation_id)
        if remediation.status != RemediationStatus.GENERATING:
            return
        issues = list(remediation.issues)
        files = snapshot_files(session.get_one(Scan, remediation.scan_id).snapshot)
    outcome = propose_fix(get_provider(), files, issues, _retriever())
    with session_scope() as session:
        store_proposal(session, session.get_one(Remediation, remediation_id), outcome)


def handle_ai_review(payload: Payload) -> None:
    from app.ai.gateway import get_provider
    from app.iac.blocks import BlockIndex
    from app.scanners.normalize import group_findings
    from app.services.ai_tasks import detect
    from app.services.scans import to_finding, to_issue

    scan_id = uuid.UUID(payload["scan_id"])
    with session_scope() as session:
        scan = session.get_one(Scan, scan_id)
        scan.ai_review_status = JobStatus.RUNNING
        files = snapshot_files(scan.snapshot)
    findings, result = detect(get_provider(), files)
    with session_scope() as session:
        scan = session.get_one(Scan, scan_id)
        existing = {issue.issue_key: issue for issue in scan.issues}
        added = 0
        for group in group_findings(findings, BlockIndex(files)):
            issue = existing.get(group.key)
            if issue is None:
                session.add(to_issue(group, scan.id))
                added += 1
            elif "ai" not in issue.tools:
                issue.tools = sorted([*issue.tools, "ai"])
                issue.findings.extend(to_finding(f) for f in group.findings)
        scan.ai_review_status, scan.ai_review_error = JobStatus.DONE, None
        audit.record(
            session, actor=audit.SYSTEM, action="scan.ai_reviewed", entity_type="scan", entity_id=scan.id,
            project_id=scan.project_id,
            detail={"model": result.model, "findings": len(findings), "not_seen_by_scanners": added},
        )  # fmt: skip


def handle_evaluate(payload: Payload) -> None:
    from app.ai.gateway import get_provider
    from app.evaluation.dataset import default_dataset_dir, load_dataset, load_dataset_from_store
    from app.evaluation.runner import EvaluationError, remote_scan, run_evaluation
    from app.storage.artifacts import StorageError, get_store

    run_id = uuid.UUID(payload["evaluation_id"])

    def progress(stage: str, done: int, total: int) -> None:
        with session_scope() as session:
            session.get_one(EvaluationRun, run_id).progress = {"stage": stage, "done": done, "total": total}

    try:
        if get_settings().evaluation_dataset == "storage":
            dataset = load_dataset_from_store(get_store(), "iac-bench")
        else:
            dataset = load_dataset(default_dataset_dir())
    except (ValueError, StorageError) as exc:
        raise EvaluationError(f"The benchmark could not be loaded. {exc}") from exc

    units = dataset.units
    with session_scope() as session:
        run = session.get_one(EvaluationRun, run_id)
        run.status, include_ai = JobStatus.RUNNING, run.include_ai
        run.dataset = {
            "name": dataset.name,
            "sha256": dataset.sha256,
            "cases": len(dataset.cases),
            "units": len(units),
            "vulnerable": sum(u.vulnerable for u in units),
            "secure": sum(not u.vulnerable for u in units),
        }
    provider = get_provider() if include_ai else None
    results = run_evaluation(dataset, remote_scan, provider, _retriever() if provider else None, progress)
    with session_scope() as session:
        run = session.get_one(EvaluationRun, run_id)
        record = {"id": str(run_id), "provider": run.provider, "dataset": run.dataset, "results": results}
    try:
        # The database keeps the results either way; a failed copy is logged, not fatal.
        location = get_store().put(
            f"results/evaluations/{run_id}/results.json", json.dumps(record, indent=2).encode(), "application/json"
        )
        logger.info("Evaluation stored", extra={"event": "evaluation_stored", "path": location})
    except StorageError:
        logger.exception("Evaluation results not stored", extra={"event": "evaluation_store_failed"})
    with session_scope() as session:
        run = session.get_one(EvaluationRun, run_id)
        run.results, run.status, run.finished_at = results, JobStatus.DONE, utcnow()


HANDLERS: dict[str, dict[str, Callable[[Payload], Payload | None]]] = {
    jobs.SCAN_QUEUE: {"scan": handle_scan, "scan_files": handle_scan_files},
    jobs.AI_QUEUE: {
        "analyze": handle_analyze,
        "fix": handle_fix,
        "ai_review": handle_ai_review,
    },
    jobs.EVALUATION_QUEUE: {"evaluate": handle_evaluate},
}
KINDS = {"scan": [jobs.SCAN_QUEUE], "ai": [jobs.AI_QUEUE, jobs.EVALUATION_QUEUE]}
# An evaluation makes many paid calls, so it is never repeated automatically.
NO_RETRY = {"evaluate"}


def _mark_failed(kind: str, payload: Payload, message: str) -> None:
    """Show a final failure on the record the user is looking at."""
    with session_scope() as session:
        match kind:
            case "scan":
                scan = session.get_one(Scan, uuid.UUID(payload["scan_id"]))
                scan.status, scan.error, scan.finished_at = ScanStatus.FAILED, message, utcnow()
            case "analyze":
                analysis = session.get_one(Analysis, uuid.UUID(payload["analysis_id"]))
                analysis.status, analysis.error = JobStatus.FAILED, message
            case "fix":
                remediation = session.get_one(Remediation, uuid.UUID(payload["remediation_id"]))
                remediation.status, remediation.error = RemediationStatus.FAILED, message
            case "ai_review":
                scan = session.get_one(Scan, uuid.UUID(payload["scan_id"]))
                scan.ai_review_status, scan.ai_review_error = JobStatus.FAILED, message
            case "evaluate":
                run = session.get_one(EvaluationRun, uuid.UUID(payload["evaluation_id"]))
                run.status, run.error, run.finished_at = JobStatus.FAILED, message, utcnow()


def _classify(exc: Exception) -> tuple[str, bool]:
    """User-facing message and whether another attempt could help."""
    from app.ai.provider import ProviderError
    from app.ai.redaction import SecretLeakError
    from app.evaluation.runner import EvaluationError

    if isinstance(exc, ProviderError):
        return str(exc), exc.retryable
    if isinstance(exc, SecretLeakError | EvaluationError):
        return str(exc), False
    return "An internal error occurred. See the worker log for details.", True


def run_once(queue: str) -> bool:
    """Process one job. Returns False if the queue is empty."""
    with session_scope() as session:
        job = jobs.claim(session, queue)
        if job is None:
            return False
        job_id, kind, payload = job.id, job.kind, job.payload
        interrupted = kind in NO_RETRY and job.attempts > 1
        if interrupted:
            job.status, job.error = JobStatus.FAILED, "The worker restarted."
    if interrupted:
        _mark_failed(kind, payload, "The worker restarted during this run. Start a new one.")
        return True
    extra = {"job_id": job_id, "kind": kind}
    started = time.monotonic()
    try:
        result = HANDLERS[queue][kind](payload)
    except Exception as exc:  # a job must never take the worker down
        logger.exception("Job failed", extra=extra | {"event": "job_failed"})
        message, retryable = _classify(exc)
        with session_scope() as session:
            will_retry = jobs.retry_or_fail(
                session.get_one(Job, job_id), message, retryable=retryable and kind not in NO_RETRY
            )
        if not will_retry:
            _mark_failed(kind, payload, message)
        return True
    with session_scope() as session:
        job = session.get_one(Job, job_id)
        job.status, job.result, job.error = JobStatus.DONE, result, None
    duration = round((time.monotonic() - started) * 1000)
    logger.info("Job finished", extra=extra | {"event": "job_finished", "duration_ms": duration})
    return True


def _heartbeat(queue: str, info: Payload) -> None:
    while not stop.is_set():
        try:
            with session_scope() as session:
                session.merge(WorkerHeartbeat(queue=queue, seen_at=utcnow(), info=info))
        except Exception:  # the database may be restarting
            logger.warning("Heartbeat failed", exc_info=True)
        stop.wait(15)


def _prepare(queue: str) -> Payload:
    """Start-up work. Returns details shown on the system page."""
    if queue == jobs.SCAN_QUEUE:
        from app.scanners.runner import build_scanners

        versions: Payload = {}
        for scanner in build_scanners(get_settings()):
            try:
                versions[scanner.name] = scanner.version()
            except Exception as exc:  # show it on the system page and keep the other scanners working
                logger.exception("Scanner unavailable", extra={"event": "scanner_unavailable", "kind": scanner.name})
                versions[scanner.name] = f"unavailable: {exc}"[:200]
        return {"scanners": versions}

    from app.ai.gateway import get_provider
    from app.rag.embeddings import get_embedder
    from app.rag.retrieve import ensure_index

    with session_scope() as session:
        passages = ensure_index(session, get_embedder())
    info: Payload = {"provider": get_settings().llm_provider, "passages": passages}
    try:
        provider = get_provider()
        info |= {"model": provider.model_for("default"), "is_mock": provider.is_mock}
    except Exception as exc:  # misconfigured provider: each job then fails with its own message
        logger.exception("LLM provider unavailable", extra={"event": "provider_unavailable"})
        info["error"] = str(exc)[:200]
    return info


def _work(queue: str) -> None:
    """Process one queue until the worker is told to stop."""
    while not stop.is_set():
        try:
            busy = run_once(queue)
        except Exception:  # database unavailable: wait and try again
            logger.exception("Queue error", extra={"event": "queue_error"})
            busy = False
        if not busy:
            stop.wait(1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kinds", choices=sorted(KINDS), required=True)
    queue, *others = KINDS[parser.parse_args().kinds]
    configure_logging(get_settings().log_level)
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: stop.set())

    info = _prepare(queue)
    with session_scope() as session:
        for name in (queue, *others):
            jobs.release_stale(session, name, everything=True)
    threading.Thread(target=_heartbeat, args=(queue, info), daemon=True).start()
    logger.info("Worker ready", extra={"event": "worker_ready", "kind": queue})
    for name in others:
        threading.Thread(target=_work, args=(name,), daemon=True).start()
    _work(queue)


if __name__ == "__main__":
    main()

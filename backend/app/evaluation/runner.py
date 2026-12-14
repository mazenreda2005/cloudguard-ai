"""Run the benchmark: scanner baseline, AI detection, AI repair, rescan."""

import logging
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict
from functools import partial
from typing import Any

from app.ai.provider import LLMProvider, ProviderError
from app.ai.redaction import SecretLeakError
from app.db import session_scope
from app.evaluation.dataset import Case, Dataset
from app.evaluation.metrics import Prediction, RepairCounts, confusion
from app.iac.blocks import BlockIndex
from app.models import Job, JobStatus, Severity
from app.scanners.base import RawFinding, ToolRun
from app.scanners.controls import TOOLS, get_catalogue
from app.scanners.normalize import IssueGroup, group_findings
from app.services import jobs
from app.services.ai_tasks import Retriever, detect, propose_fix
from app.services.compare import compare_issues

logger = logging.getLogger(__name__)

ScanFunction = Callable[[Mapping[str, str]], tuple[list[RawFinding], list[ToolRun]]]
Progress = Callable[[str, int, int], None]
Groups = dict[str, list[IssueGroup]]


class EvaluationError(RuntimeError):
    """The run cannot produce trustworthy numbers."""


class _Issue:
    """Adapts IssueGroup to the interface that stored issues have."""

    def __init__(self, group: IssueGroup) -> None:
        self.issue_key, self.title, self.severity = group.key, group.title, group.severity.value
        self.file_path, self.resource, self.tools = group.file_path, group.resource, group.tools
        self.control_id, self.start_line = group.control_id, group.start_line


def remote_scan(files: Mapping[str, str], timeout: int = 1800) -> tuple[list[RawFinding], list[ToolRun]]:
    """Have the isolated scan worker scan the files, so scanners never run in this process."""
    with session_scope() as session:
        job_id = jobs.enqueue(session, jobs.SCAN_QUEUE, "scan_files", {"files": dict(files)}).id
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        time.sleep(2)
        with session_scope() as session:
            job = session.get_one(Job, job_id)
            if job.status == JobStatus.FAILED:
                raise EvaluationError(f"The scan failed: {job.error}")
            if job.status == JobStatus.DONE and job.result:
                findings = [RawFinding(**{**f, "severity": Severity(f["severity"])}) for f in job.result["findings"]]
                return findings, [ToolRun(**r) for r in job.result["runs"]]
    raise EvaluationError("The scan worker did not answer in time. Check that it is running.")


def _scan_cases(
    scan: ScanFunction, cases: Mapping[str, Mapping[str, str]], report: Callable[[int, int], None]
) -> tuple[Groups, dict[str, str]]:
    """Scan every case alone. Returns the findings per case and the scanner versions.

    Scanning all cases in one pass would be far quicker but wrong: KICS connects resources of the same name
    across folders, so a fix in one case could hide or create findings in another.
    """
    groups: Groups = {}
    versions: dict[str, str] = {}
    for number, (case, files) in enumerate(cases.items()):
        report(number, len(cases))
        findings, runs = scan(files)
        if failed := [r.tool for r in runs if not r.ok]:
            raise EvaluationError(f"These scanners failed, so results would be misleading: {', '.join(failed)}.")
        groups[case] = group_findings(findings, BlockIndex(files))
        versions |= {r.tool: r.version for r in runs}
    return groups, versions


def _predictions(groups: Groups, tools: Iterable[str]) -> set[Prediction]:
    wanted = set(tools)
    return {
        (case, g.resource, g.control_id)
        for case, members in groups.items()
        for g in members
        if g.control_id and wanted & set(g.tools)
    }


def _repair(
    dataset: Dataset,
    baseline: Groups,
    scan: ScanFunction,
    provider: LLMProvider,
    retriever: Retriever,
    progress: Progress,
) -> dict[str, Any]:
    """Fix each labelled vulnerability a scanner found, one at a time, from the original files."""
    targets: list[tuple[Case, IssueGroup]] = []
    not_verifiable = 0
    for case in dataset.cases:
        groups = {(g.resource, g.control_id): g for g in baseline[case.id]}
        for unit in case.units:
            if unit.vulnerable:
                if group := groups.get((unit.resource, unit.control_id)):
                    targets.append((case, group))
                else:
                    not_verifiable += 1  # no scanner sees it, so no scanner can confirm a fix

    rows: list[dict[str, Any]] = []
    patched: dict[str, dict[str, str]] = {}
    slots: list[str | None] = []
    slot: str | None
    for number, (case, group) in enumerate(targets):
        progress("repair", number, len(targets))
        row: dict[str, Any] = {"case": case.id, "resource": group.resource, "control": group.control_id}
        rows.append(row)
        slots.append(None)
        try:
            fix = propose_fix(provider, case.files, [_Issue(group)], retriever)
        except (ProviderError, SecretLeakError) as exc:
            row |= {"outcome": "errored", "detail": str(exc)}
            continue
        row |= {"model": fix.model, "attempts": fix.attempts, "diff": fix.patch.diff}
        if not fix.proposal.can_fix:
            row |= {"outcome": "declined", "detail": fix.proposal.rationale}
        elif fix.patch.errors:
            row |= {"outcome": "blocked", "detail": " ".join(fix.patch.errors)}
        else:
            slots[-1] = slot = f"r{number:03d}"
            patched[slot] = {**case.files, **fix.patch.files}

    after, _ = _scan_cases(scan, patched, partial(progress, "verification"))
    verified = regressed = 0
    for row, slot, (case, group) in zip(rows, slots, targets, strict=True):
        if slot is None:
            continue
        result = compare_issues(
            [_Issue(g) for g in baseline[case.id]],
            [_Issue(g) for g in after[slot]],
            TOOLS,  # _scan_cases raises if any tool failed
            TOOLS,
        )
        new = sorted(g.title for g in after[slot] if g.key in result.regressions)
        target_fixed = group.key in result.fixed
        row["target_fixed"] = target_fixed
        row["new_minor"] = sorted(g.title for g in after[slot] if g.key in result.minor)
        row["outcome"] = "regressed" if new else "verified" if target_fixed else "unresolved"
        row["detail"] = "; ".join(new)
        regressed += bool(new)
        verified += target_fixed and not new
    counts = RepairCounts(
        attempted=len(rows),
        declined=sum(r["outcome"] == "declined" for r in rows),
        errored=sum(r["outcome"] == "errored" for r in rows),
        blocked=sum(r["outcome"] == "blocked" for r in rows),
        applied=len(patched),
        verified=verified,
        regressed=regressed,
    )
    return {**counts.to_dict(), "not_verifiable": not_verifiable, "rows": rows}


def run_evaluation(
    dataset: Dataset,
    scan: ScanFunction,
    provider: LLMProvider | None,
    retriever: Retriever | None,
    progress: Progress,
) -> dict[str, Any]:
    """Return all metrics plus the evidence needed to check them."""
    units = dataset.units
    originals = {case.id: case.files for case in dataset.cases}
    baseline, versions = _scan_cases(scan, originals, partial(progress, "baseline_scan"))

    predictions: dict[str, set[Prediction]] = {tool: _predictions(baseline, [tool]) for tool in TOOLS}
    predictions["scanners"] = _predictions(baseline, TOOLS)
    detection_errors: list[dict[str, str]] = []
    repair: dict[str, Any] | None = None

    if provider and retriever:
        controls = [get_catalogue().controls[c] for c in dataset.control_ids]
        found: set[Prediction] = set()
        for number, case in enumerate(dataset.cases):
            progress("ai_detection", number, len(dataset.cases))
            try:
                findings, _ = detect(provider, case.files, controls)
            except (ProviderError, SecretLeakError) as exc:
                # A failed call counts as "found nothing" and is listed, never dropped.
                detection_errors.append({"case": case.id, "error": str(exc)})
                continue
            found |= _predictions({case.id: group_findings(findings, BlockIndex(case.files))}, ["ai"])
        predictions["ai"] = found
        predictions["scanners_and_ai"] = found | predictions["scanners"]
        repair = _repair(dataset, baseline, scan, provider, retriever, progress)

    labelled = {(u.case_id, u.resource, u.control_id) for u in units}
    return {
        "detectors": {
            name: {**confusion(units, predicted).to_dict(), "outside_labels": len(predicted - labelled)}
            for name, predicted in predictions.items()
        },
        "by_control": [
            {
                "control": control,
                "units": sum(u.control_id == control for u in units),
                "detectors": {
                    name: asdict(confusion([u for u in units if u.control_id == control], predicted))
                    for name, predicted in predictions.items()
                },
            }
            for control in dataset.control_ids
        ],
        "units": [
            {
                "case": u.case_id,
                "resource": u.resource,
                "control": u.control_id,
                "vulnerable": u.vulnerable,
                "reported_by": [n for n, p in predictions.items() if (u.case_id, u.resource, u.control_id) in p],
            }
            for u in units
        ],
        "repair": repair,
        "detection_errors": detection_errors,
        "tool_versions": versions,
    }

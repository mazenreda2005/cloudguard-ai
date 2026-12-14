"""Compare the issues found before and after a change."""

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from app.iac.blocks import folder_of
from app.models import Severity

AI_TOOL = "ai"
# A new finding of this severity or worse is a security regression. Less severe new
# findings are mostly hygiene rules that a fix makes applicable, such as "versioning
# has no MFA delete" after versioning is enabled. They are listed, but separately.
REGRESSION_THRESHOLD = Severity.MEDIUM


class IssueLike(Protocol):
    issue_key: str
    title: str
    severity: str
    file_path: str
    resource: str
    tools: list[str]


@dataclass(frozen=True)
class Comparison:
    """Issue keys by outcome."""

    fixed: frozenset[str]
    unresolved: frozenset[str]
    regressions: frozenset[str]
    minor: frozenset[str]
    # A tool that reported the issue worked in only one of the two scans, so nothing is proven.
    unverified: frozenset[str]


def scanner_tools(issue: IssueLike) -> set[str]:
    return set(issue.tools) - {AI_TOOL}


def compare_issues(
    before: Iterable[IssueLike], after: Iterable[IssueLike], tools_before: Iterable[str], tools_after: Iterable[str]
) -> Comparison:
    """AI-only issues are ignored: the AI review does not run on both sides."""
    old = {i.issue_key: i for i in before if scanner_tools(i)}
    new = {i.issue_key: i for i in after if scanner_tools(i)}
    ran_before, ran_after = {*tools_before, "cloudguard"}, {*tools_after, "cloudguard"}
    gone = old.keys() - new.keys()
    added = new.keys() - old.keys()
    unknown_before = {key for key in added if not scanner_tools(new[key]) & ran_before}
    added -= unknown_before
    regressions = {key for key in added if Severity(new[key].severity).rank <= REGRESSION_THRESHOLD.rank}
    unknown_after = {key for key in gone if not scanner_tools(old[key]) <= ran_after}
    return Comparison(
        fixed=frozenset(gone - unknown_after),
        unresolved=frozenset(old.keys() & new.keys()),
        regressions=frozenset(regressions),
        minor=frozenset(added - regressions),
        unverified=frozenset(unknown_after | unknown_before),
    )


def describe(issue: IssueLike) -> dict[str, Any]:
    return {
        "issue_id": str(getattr(issue, "id", "")),
        "title": issue.title,
        "severity": issue.severity,
        "file_path": issue.file_path,
        "resource": issue.resource,
        "tools": issue.tools,
    }


def severity_counts(issues: Iterable[IssueLike]) -> dict[str, int]:
    counts = dict.fromkeys((s.value for s in Severity), 0)
    for issue in issues:
        if scanner_tools(issue):
            counts[issue.severity] += 1
    return counts


def build_report(
    before: Sequence[IssueLike], after: Sequence[IssueLike], tools_before: Iterable[str], tools_after: Iterable[str],
    baseline_scan_id: uuid.UUID, scan_id: uuid.UUID,
) -> tuple[Comparison, dict[str, Any]]:  # fmt: skip
    """Comparison plus the JSON stored on the snapshot and shown in the dashboard."""
    result = compare_issues(before, after, tools_before, tools_after)
    old = {i.issue_key: i for i in before}
    new = {i.issue_key: i for i in after}

    def listed(keys: Iterable[str], source: dict[str, IssueLike]) -> list[dict[str, Any]]:
        return sorted(
            (describe(source[k]) for k in keys),
            key=lambda d: (Severity(d["severity"]).rank, d["file_path"], d["title"]),
        )

    return result, {
        "baseline_scan_id": str(baseline_scan_id),
        "scan_id": str(scan_id),
        "before": severity_counts(before),
        "after": severity_counts(after),
        "fixed": listed(result.fixed, old),
        "unresolved": listed(result.unresolved, new),
        "regressions": listed(result.regressions, new),
        "minor": listed(result.minor, new),
        "unverified": listed(result.unverified, new | old),
    }


def attributable(issue: IssueLike, touched: set[tuple[str, str]]) -> bool:
    return (folder_of(issue.file_path), issue.resource) in touched

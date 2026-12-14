"""Group raw findings from every tool into issues."""

import hashlib
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

from app.iac.blocks import BlockIndex, folder_of
from app.models import Severity
from app.scanners.base import RawFinding
from app.scanners.controls import get_catalogue


@dataclass
class IssueGroup:
    """Findings about one control (or one unmapped rule) on one resource."""

    key: str
    control_id: str | None
    title: str
    severity: Severity
    category: str
    file_path: str
    resource: str
    start_line: int
    end_line: int
    findings: list[RawFinding] = field(default_factory=list)

    @property
    def tools(self) -> list[str]:
        return sorted({f.tool for f in self.findings})


def issue_key(identity: str, folder: str, resource: str) -> str:
    """Stable across scans: no line numbers, which move when a file is edited."""
    return hashlib.sha256(f"{identity}\0{folder}\0{resource}".encode()).hexdigest()


def group_findings(findings: Iterable[RawFinding], index: BlockIndex) -> list[IssueGroup]:
    catalogue = get_catalogue()
    buckets: dict[str, list[tuple[RawFinding, str, str]]] = defaultdict(list)
    for finding in findings:
        control = catalogue.control_for(finding.tool, finding.rule_id, finding.title)
        block = index.at(finding.file_path, finding.start_line)
        resource = index.primary(block).address if block else finding.file_path
        identity = control.id if control else f"{finding.tool}:{finding.rule_id}"
        buckets[issue_key(identity, folder_of(finding.file_path), resource)].append(
            (finding, resource, control.id if control else "")
        )

    groups: list[IssueGroup] = []
    for key, members in buckets.items():
        first, resource, control_id = members[0]
        control = catalogue.controls.get(control_id)
        # Point at the most specific line any tool gave us.
        closest = min((m[0] for m in members), key=lambda f: (f.end_line - f.start_line, f.start_line))
        groups.append(
            IssueGroup(
                key=key,
                control_id=control_id or None,
                title=control.title if control else first.title,
                severity=control.severity if control else min((m[0].severity for m in members), key=lambda s: s.rank),
                category=control.category if control else "other",
                file_path=closest.file_path,
                resource=resource,
                start_line=closest.start_line,
                end_line=closest.end_line,
                findings=[m[0] for m in members],
            )
        )
    return sorted(groups, key=lambda g: (g.severity.rank, g.file_path, g.start_line, g.title))

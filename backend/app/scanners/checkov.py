"""Checkov adapter."""

import json
from pathlib import Path

from app.config import Settings
from app.models import Severity
from app.scanners.base import RawFinding, ScannerError, relative_to, run_tool


class CheckovScanner:
    name = "checkov"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def version(self) -> str:
        return run_tool([self._settings.checkov_path, "--version"], cwd=Path("/tmp"), timeout=60).strip()  # noqa: S108

    def scan(self, source: Path, scratch: Path) -> list[RawFinding]:
        output = run_tool(
            [
                self._settings.checkov_path, "--directory", str(source), "--output", "json", "--compact", "--quiet",
                "--soft-fail", "--skip-download", "--download-external-modules", "false",
                "--framework", "terraform", "kubernetes", "secrets",
            ],
            cwd=scratch, timeout=self._settings.scan_timeout_seconds,
        )  # fmt: skip
        return parse_checkov(output, source)


def parse_checkov(output: str, source: Path) -> list[RawFinding]:
    try:
        data = json.loads(output)
    except json.JSONDecodeError as exc:
        raise ScannerError("Checkov returned invalid JSON.") from exc
    findings: dict[tuple[str, str, int, int], RawFinding] = {}
    for report in data if isinstance(data, list) else [data]:
        # With nothing to scan Checkov returns a bare summary without "results".
        for check in report.get("results", {}).get("failed_checks", []):
            start, end = (max(int(n), 1) for n in check["file_line_range"])
            path = relative_to(source, check["file_abs_path"])
            # Open-source Checkov has no severities; the control supplies one when mapped.
            findings[check["check_id"], path, start, end] = RawFinding(
                tool="checkov",
                rule_id=check["check_id"],
                title=check["check_name"],
                description="",
                severity=Severity.LOW,
                file_path=path,
                start_line=start,
                end_line=max(start, end),
                guideline_url=check.get("guideline"),
            )
    return list(findings.values())

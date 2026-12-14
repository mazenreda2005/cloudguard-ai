"""Trivy adapter, misconfiguration scanning only."""

import json
from pathlib import Path

from app.config import Settings
from app.models import Severity
from app.scanners.base import RawFinding, ScannerError, relative_to, run_tool

_SEVERITIES = {s.value.upper(): s for s in Severity}


class TrivyScanner:
    name = "trivy"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def version(self) -> str:
        output = run_tool([self._settings.trivy_path, "--version"], cwd=Path("/tmp"), timeout=60)  # noqa: S108
        return output.splitlines()[0].rsplit(" ", 1)[-1]

    def scan(self, source: Path, scratch: Path) -> list[RawFinding]:
        # --skip-check-update uses the checks embedded in the binary, so results
        # are reproducible and no network access is needed.
        output = run_tool(
            [
                self._settings.trivy_path, "config", "--format", "json", "--quiet", "--skip-check-update",
                "--disable-telemetry", "--skip-version-check", "--misconfig-scanners", "terraform,kubernetes",
                "--cache-dir", str(scratch / "trivy"), str(source),
            ],
            cwd=scratch, timeout=self._settings.scan_timeout_seconds,
        )  # fmt: skip
        return parse_trivy(output, source)


def parse_trivy(output: str, source: Path) -> list[RawFinding]:
    try:
        data = json.loads(output)
    except json.JSONDecodeError as exc:
        raise ScannerError("Trivy returned invalid JSON.") from exc
    findings: dict[tuple[str, str, int], RawFinding] = {}
    for result in data.get("Results") or []:
        for item in result.get("Misconfigurations") or []:
            cause = item.get("CauseMetadata") or {}
            start = max(int(cause.get("StartLine") or 1), 1)
            path = relative_to(source, result["Target"])
            findings[item["ID"], path, start] = RawFinding(
                tool="trivy",
                rule_id=item["ID"],
                title=item["Title"].strip(),
                description=item.get("Message") or item.get("Description") or "",
                severity=_SEVERITIES.get(item["Severity"], Severity.INFO),
                file_path=path,
                start_line=start,
                end_line=max(start, int(cause.get("EndLine") or start)),
                guideline_url=item.get("PrimaryURL"),
            )
    return list(findings.values())

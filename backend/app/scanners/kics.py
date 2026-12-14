"""KICS adapter."""

import json
from pathlib import Path

from app.config import Settings
from app.models import Severity
from app.scanners.base import RawFinding, ScannerError, relative_to, run_tool

_SEVERITIES = {s.value.upper(): s for s in Severity} | {"TRACE": Severity.INFO}


class KicsScanner:
    name = "kics"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def version(self) -> str:
        output = run_tool([self._settings.kics_path, "version"], cwd=Path("/tmp"), timeout=60)  # noqa: S108
        return output.strip().rsplit(" ", 1)[-1].removeprefix("v")

    def scan(self, source: Path, scratch: Path) -> list[RawFinding]:
        assets = Path(self._settings.kics_assets)
        output_dir = scratch / "kics"
        run_tool(
            [
                self._settings.kics_path, "scan", "--path", str(source), "--output-path", str(output_dir),
                "--queries-path", str(assets / "queries"), "--libraries-path", str(assets / "libraries"),
                "--report-formats", "json", "--type", "Terraform,Kubernetes", "--no-progress",
                "--exclude-gitignore", "--ignore-on-exit", "results",
            ],
            cwd=scratch, timeout=self._settings.scan_timeout_seconds,
        )  # fmt: skip
        try:
            report = (output_dir / "results.json").read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            raise ScannerError("KICS did not write a report.") from exc
        return parse_kics(report, source)


def parse_kics(report: str, source: Path) -> list[RawFinding]:
    try:
        data = json.loads(report)
    except json.JSONDecodeError as exc:
        raise ScannerError("KICS returned invalid JSON.") from exc
    findings: dict[tuple[str, str, int], RawFinding] = {}
    for query in data.get("queries") or []:
        for hit in query["files"]:
            line = max(int(hit["line"]), 1)
            path = relative_to(source, hit["file_name"])
            # actual_value and search_value are left out: they can contain the secret that was found.
            findings[query["query_id"], path, line] = RawFinding(
                tool="kics",
                rule_id=query["query_id"],
                title=query["query_name"],
                description=query.get("description", ""),
                severity=_SEVERITIES.get(query["severity"], Severity.INFO),
                file_path=path,
                start_line=line,
                end_line=line,
                guideline_url=query.get("query_url"),
            )
    return list(findings.values())

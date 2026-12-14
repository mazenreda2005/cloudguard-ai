"""Run every scanner over a file set inside a throwaway directory."""

import logging
import re
import tempfile
import time
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path

from app.config import Settings, get_settings
from app.models import Severity
from app.scanners.base import RawFinding, Scanner, ScannerError, ToolRun
from app.scanners.checkov import CheckovScanner
from app.scanners.kics import KicsScanner
from app.scanners.trivy import TrivyScanner

logger = logging.getLogger(__name__)

# Comments that make a scanner skip a finding.
SUPPRESSION = re.compile(r"(checkov:skip|bridgecrew:skip|kics-scan\s+(ignore|disable)|(trivy|tfsec):ignore)", re.I)


def build_scanners(settings: Settings) -> list[Scanner]:
    return [CheckovScanner(settings), KicsScanner(settings), TrivyScanner(settings)]


@lru_cache
def _version(scanner_type: type[Scanner]) -> str:
    return scanner_type(get_settings()).version()  # type: ignore[call-arg]


def find_suppressions(files: Mapping[str, str]) -> list[RawFinding]:
    """Report suppression comments, so uploaded code cannot silently hide problems."""
    return [
        RawFinding(
            tool="cloudguard",
            rule_id="CG_SUPPRESSION",
            title="Scanner suppression comment",
            description="This comment tells a scanner to ignore findings, so results here may be incomplete.",
            severity=Severity.MEDIUM,
            file_path=path,
            start_line=number,
            end_line=number,
        )
        for path, text in files.items()
        for number, line in enumerate(text.splitlines(), 1)
        if SUPPRESSION.search(line)
    ]


def scan_files(
    files: Mapping[str, str], scanners: list[Scanner] | None = None
) -> tuple[list[RawFinding], list[ToolRun]]:
    """Scan validated files. One tool failing does not stop the others."""
    scanners = build_scanners(get_settings()) if scanners is None else scanners
    findings: list[RawFinding] = find_suppressions(files)
    runs: list[ToolRun] = []
    with tempfile.TemporaryDirectory(prefix="cloudguard-") as temp:
        source, scratch = Path(temp, "source"), Path(temp, "scratch")
        source.mkdir()
        scratch.mkdir()
        for path, text in files.items():
            target = source / path
            if not target.resolve().is_relative_to(source.resolve()):
                raise ValueError(f"unsafe path: {path}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8", newline="\n")
        for scanner in scanners:
            started = time.monotonic()
            version, error, results = "", None, []
            try:
                version = _version(type(scanner))
                results = scanner.scan(source, scratch)
                # A wrong path would detach findings from their resource without any visible error.
                if unknown := {f.file_path for f in results} - files.keys():
                    results = []
                    raise ScannerError(f"The scanner reported an unknown file: {min(unknown)[:200]}")
            except (ScannerError, OSError, KeyError, TypeError, ValueError) as exc:
                logger.exception("Scanner failed", extra={"event": "scanner_failed", "kind": scanner.name})
                error = str(exc)[:500] or type(exc).__name__
            duration = round((time.monotonic() - started) * 1000)
            findings.extend(results)
            runs.append(ToolRun(scanner.name, version, error is None, len(results), duration, error))
    return findings, runs

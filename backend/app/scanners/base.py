"""Shared scanner types and the subprocess wrapper."""

import os
import re
import signal
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.models import Severity


class ScannerError(RuntimeError):
    """The scanner did not produce a usable result."""


@dataclass(frozen=True)
class RawFinding:
    """One scanner result, reduced to the fields every tool provides."""

    tool: str
    rule_id: str
    title: str
    description: str
    severity: Severity
    file_path: str
    start_line: int
    end_line: int
    guideline_url: str | None = None
    is_mock: bool = False


@dataclass(frozen=True)
class ToolRun:
    tool: str
    version: str
    ok: bool
    finding_count: int
    duration_ms: int
    error: str | None = None


class Scanner(Protocol):
    name: str

    def version(self) -> str: ...

    def scan(self, source: Path, scratch: Path) -> list[RawFinding]:
        """Scan source and return findings with paths relative to it."""
        ...


def run_tool(args: list[str], *, cwd: Path, timeout: int, ok_codes: tuple[int, ...] = (0,)) -> str:
    """Run a scanner without a shell and with an empty environment.

    The environment is built from scratch so database, cloud and LLM
    credentials are never visible to third-party binaries. The working
    directory is a scratch folder, never the uploaded code, because scanners
    load configuration from the directory they start in.
    """
    env = {"PATH": "/usr/bin:/bin", "HOME": str(cwd), "LANG": "C.UTF-8", "TMPDIR": str(cwd), "NO_COLOR": "1"}
    process = subprocess.Popen(
        args, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
        text=True, errors="replace", start_new_session=True,
    )  # fmt: skip
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        raise ScannerError(f"Timed out after {timeout} seconds.") from exc
    if process.returncode not in ok_codes:
        detail = " ".join((stderr or stdout).split())[-400:]
        raise ScannerError(f"Exited with code {process.returncode}: {detail}")
    return stdout


def relative_to(source: Path, reported: str) -> str:
    """Turn a path reported by a tool into one relative to the scanned folder."""
    path = Path(reported)
    if path.is_absolute() and path.is_relative_to(source):
        return path.relative_to(source).as_posix()
    # KICS reports paths relative to its working directory, such as ../source/main.tf.
    relative = re.sub(r"^(?:\.\.?/)+", "", path.as_posix())
    return relative.removeprefix(f"{source.name}/").lstrip("/")

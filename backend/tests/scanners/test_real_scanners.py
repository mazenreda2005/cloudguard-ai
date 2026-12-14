"""The real scanner binaries. Skipped unless run in the scanner image: scripts/test.sh --scanners."""

import shutil
from pathlib import Path

import pytest

from app.config import get_settings
from app.evaluation.dataset import default_dataset_dir, load_dataset
from app.evaluation.runner import run_evaluation
from app.scanners.checkov import CheckovScanner
from app.scanners.runner import scan_files

pytestmark = [
    pytest.mark.scanners,
    pytest.mark.skipif(not shutil.which(get_settings().kics_path), reason="needs the scanner image"),
]


def test_baseline_on_the_benchmark() -> None:
    result = run_evaluation(load_dataset(default_dataset_dir()), scan_files, None, None, lambda *_: None)
    detectors = result["detectors"]
    # Loose limits: they catch a broken adapter, not a small change in scanner rules.
    for tool in ("checkov", "kics", "trivy"):
        assert detectors[tool]["recall"] > 0.6, tool
        assert detectors[tool]["false_positive_rate"] < 0.1, tool
    assert detectors["scanners"]["recall"] >= max(detectors[t]["recall"] for t in ("checkov", "kics", "trivy"))


def test_uploaded_code_is_not_executed() -> None:
    """An external data source would run its program during a Terraform plan."""
    marker = Path("/tmp/cloudguard-executed")
    files = {"main.tf": f'data "external" "x" {{\n  program = ["sh", "-c", "touch {marker}"]\n}}\n'}
    _, runs = scan_files(files)
    assert all(r.ok for r in runs), runs
    assert not marker.exists()


def test_project_without_resources_is_not_an_error() -> None:
    _, runs = scan_files({"main.tf": 'variable "x" {\n  type = string\n}\n'})
    assert all(r.ok for r in runs), runs


def test_checkov_evaluates_expressions_with_the_patched_asteval() -> None:
    """The lock file overrides Checkov's own asteval version, so prove that expressions still work."""

    def rules(expression: str) -> set[str]:
        source = f'resource "aws_db_instance" "x" {{\n  engine = "mysql"\n  storage_encrypted = {expression}\n}}\n'
        findings, runs = scan_files({"main.tf": source}, [CheckovScanner(get_settings())])
        assert runs[0].ok, runs[0].error
        return {finding.rule_id for finding in findings}

    assert "CKV_AWS_16" not in rules('tobool(lower("TRUE"))')
    assert "CKV_AWS_16" in rules('tobool(lower("FALSE"))')

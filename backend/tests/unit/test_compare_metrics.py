from collections.abc import Mapping
from dataclasses import dataclass, field

import pytest

from app.evaluation.dataset import Unit, default_dataset_dir, load_dataset
from app.evaluation.metrics import RepairCounts, confusion, wilson
from app.evaluation.runner import run_evaluation
from app.scanners.base import RawFinding, ToolRun
from app.services.compare import compare_issues

ALL = ["checkov", "kics", "trivy"]


@dataclass
class Issue:
    issue_key: str
    severity: str = "high"
    tools: list[str] = field(default_factory=lambda: ["trivy"])
    title: str = "t"
    file_path: str = "main.tf"
    resource: str = "r"


def test_outcomes() -> None:
    before = [Issue("gone"), Issue("stays"), Issue("ai-only", tools=["ai"])]
    after = [Issue("stays"), Issue("new"), Issue("hygiene", severity="low")]
    result = compare_issues(before, after, ALL, ALL)
    assert result.fixed == {"gone"}
    assert result.unresolved == {"stays"}
    assert result.regressions == {"new"}
    assert result.minor == {"hygiene"}
    assert result.unverified == frozenset()


def test_a_failed_scanner_proves_nothing() -> None:
    issue = Issue("x", tools=["kics", "trivy"])
    assert compare_issues([issue], [], ALL, ["trivy"]).unverified == {"x"}
    assert compare_issues([issue], [], ALL, ["trivy"]).fixed == frozenset()
    assert compare_issues([], [Issue("y")], ["kics"], ALL).regressions == frozenset()


def test_confusion_counts_labelled_units_only() -> None:
    units = [
        Unit("c", "r1", "a", True),
        Unit("c", "r2", "a", True),
        Unit("c", "r3", "a", False),
        Unit("c", "r4", "a", False),
    ]
    result = confusion(units, {("c", "r1", "a"), ("c", "r3", "a"), ("c", "unlabelled", "a")}).to_dict()
    assert (result["tp"], result["fp"], result["fn"], result["tn"]) == (1, 1, 1, 1)
    assert result["precision"] == result["recall"] == result["f1"] == result["false_positive_rate"] == 0.5


def test_undefined_ratios_are_none() -> None:
    result = confusion([], set()).to_dict()
    assert result["precision"] is None
    assert result["f1"] is None
    assert wilson(0, 0) is None


def test_wilson_matches_reference_values() -> None:
    assert wilson(8, 10) == pytest.approx([0.4902, 0.9433], abs=1e-3)


def test_repair_rates() -> None:
    rates = RepairCounts(10, declined=2, errored=1, blocked=1, applied=6, verified=4, regressed=1).to_dict()
    assert rates["verified_repair_rate"] == 0.4
    assert rates["security_regression_rate"] == pytest.approx(1 / 6)


def test_benchmark_loads_and_labels_are_valid() -> None:
    dataset = load_dataset(default_dataset_dir())
    assert len(dataset.cases) == 24
    assert sum(u.vulnerable for u in dataset.units) == 40
    assert sum(not u.vulnerable for u in dataset.units) == 42


def test_evaluation_scans_every_case_alone() -> None:
    """KICS links same-named resources across folders, so cases must never share a scan."""
    seen: list[set[str]] = []

    def scan(files: Mapping[str, str]) -> tuple[list[RawFinding], list[ToolRun]]:
        seen.append(set(files))
        return [], [ToolRun("kics", "1", True, 0, 1, None)]

    dataset = load_dataset(default_dataset_dir())
    run_evaluation(dataset, scan, None, None, lambda *_: None)
    assert seen == [set(case.files) for case in dataset.cases]

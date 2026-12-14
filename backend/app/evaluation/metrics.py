"""Detection and repair metrics. Undefined ratios are None, never 0 or 1."""

import math
from collections.abc import Collection, Iterable
from dataclasses import asdict, dataclass
from typing import Any

from app.evaluation.dataset import Unit

Prediction = tuple[str, str, str]  # case, resource, control


def ratio(part: int, whole: int) -> float | None:
    return part / whole if whole else None


def wilson(part: int, whole: int, z: float = 1.96) -> list[float] | None:
    """95% confidence interval that stays valid for small samples."""
    if not whole:
        return None
    p = part / whole
    centre = p + z * z / (2 * whole)
    margin = z * math.sqrt(p * (1 - p) / whole + z * z / (4 * whole * whole))
    scale = 1 + z * z / whole
    return [max(0.0, (centre - margin) / scale), min(1.0, (centre + margin) / scale)]


@dataclass(frozen=True)
class Confusion:
    tp: int
    fp: int
    fn: int
    tn: int

    def to_dict(self) -> dict[str, Any]:
        return {
            **asdict(self),
            "precision": ratio(self.tp, self.tp + self.fp),
            "recall": ratio(self.tp, self.tp + self.fn),
            "f1": ratio(2 * self.tp, 2 * self.tp + self.fp + self.fn),
            "false_positive_rate": ratio(self.fp, self.fp + self.tn),
            "precision_ci": wilson(self.tp, self.tp + self.fp),
            "recall_ci": wilson(self.tp, self.tp + self.fn),
            "false_positive_rate_ci": wilson(self.fp, self.fp + self.tn),
        }


def confusion(units: Iterable[Unit], predicted: Collection[Prediction]) -> Confusion:
    """Score labelled units only. Findings outside the labels are neither right nor wrong here."""
    counts = {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
    for unit in units:
        hit = (unit.case_id, unit.resource, unit.control_id) in predicted
        counts[("tp" if hit else "fn") if unit.vulnerable else ("fp" if hit else "tn")] += 1
    return Confusion(**counts)


@dataclass(frozen=True)
class RepairCounts:
    """attempted = declined + errored + blocked + applied.

    A fix that resolves its target but introduces a new finding counts as
    regressed, not as verified.
    """

    attempted: int
    declined: int
    errored: int
    blocked: int
    applied: int
    verified: int
    regressed: int

    def to_dict(self) -> dict[str, Any]:
        return {
            **asdict(self),
            "verified_repair_rate": ratio(self.verified, self.attempted),
            "verified_repair_rate_ci": wilson(self.verified, self.attempted),
            "security_regression_rate": ratio(self.regressed, self.applied),
            "security_regression_rate_ci": wilson(self.regressed, self.applied),
        }

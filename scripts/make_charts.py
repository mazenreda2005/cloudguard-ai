"""Draw the result charts for the report from an evaluation results.json.

Usage:
    python scripts/make_charts.py RESULTS_JSON [OUT_DIR]

RESULTS_JSON is the file the worker stores at results/evaluations/<run>/results.json in S3
(download it with `aws s3 cp`). OUT_DIR defaults to docs/results.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

INK = "#1f2933"
MUTED = "#616e7c"
GRID = "#e4e7eb"
SINGLE = "#9fb3c8"
COMBINED = "#2f5d8a"
VERIFIED = "#2f7d4f"
REGRESSED = "#c2410c"
DECLINED = "#bcc4cc"

DETECTORS = [("checkov", "Checkov"), ("kics", "KICS"), ("trivy", "Trivy"), ("scanners", "All three")]
METRICS = [("precision", "Precision"), ("recall", "Recall"), ("f1", "F1")]


def d_key(index: int) -> str:
    return DETECTORS[index][0]


def style(ax: plt.Axes) -> None:
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=MUTED, length=0)
    ax.xaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def detection_chart(results: dict, run: dict, out: Path) -> None:
    detectors = results["detectors"]
    fig, axes = plt.subplots(1, 3, figsize=(11, 3.4), sharey=True)
    names = [label for _, label in DETECTORS]
    for ax, (key, title) in zip(axes, METRICS, strict=True):
        values = [detectors[d][key] * 100 for d, _ in DETECTORS]
        colors = [COMBINED if d == "scanners" else SINGLE for d, _ in DETECTORS]
        ax.barh(names, values, color=colors, height=0.55, edgecolor="white", linewidth=2)
        ci = [detectors[d].get(f"{key}_ci") for d, _ in DETECTORS]
        for i, (value, interval) in enumerate(zip(values, ci, strict=True)):
            if interval:
                low, high = interval[0] * 100, interval[1] * 100
                ax.plot([low, high], [i, i], color=INK, linewidth=1)
            ax.text(2, i, f"{value:.1f}%", va="center", ha="left", color="white" if d_key(i) == "scanners" else INK,
                    fontsize=9)
        ax.set_xlim(0, 100)
        ax.set_title(title, loc="left", color=INK, fontsize=11)
        ax.invert_yaxis()
        style(ax)
    dataset = run["dataset"]
    fig.suptitle("Detection on iac-bench: single scanners (baseline) and all three combined",
                 x=0.01, ha="left", color=INK, fontsize=12)
    fig.text(0.01, -0.04,
             f"{dataset['cases']} cases, {dataset['vulnerable']} labelled problems, {dataset['secure']} labelled safe "
             "settings. Lines show 95% Wilson intervals. Run on EC2 in eu-north-1.",
             color=MUTED, fontsize=8.5)
    fig.tight_layout()
    fig.savefig(out, dpi=200, bbox_inches="tight")
    plt.close(fig)


def repair_chart(results: dict, run: dict, out: Path) -> None:
    repair = results["repair"]
    parts = [("Verified by a new scan", repair["verified"], VERIFIED),
             ("Applied, new finding (regression)", repair["regressed"], REGRESSED),
             ("No fix offered", repair["declined"] + repair["blocked"] + repair["errored"], DECLINED)]
    fig, ax = plt.subplots(figsize=(11, 1.9))
    left = 0
    for label, count, color in parts:
        if count:
            ax.barh([0], [count], left=left, color=color, height=0.5, edgecolor="white", linewidth=2)
            ax.text(left + count / 2, 0, str(count), va="center", ha="center",
                    color="white" if color != DECLINED else INK, fontsize=10)
        left += count
    ax.set_xlim(0, repair["attempted"])
    ax.set_yticks([])
    style(ax)
    ax.legend(handles=[plt.Rectangle((0, 0), 1, 1, color=c) for _, _, c in parts],
              labels=[f"{label}" for label, _, _ in parts], loc="upper center", bbox_to_anchor=(0.5, -0.35),
              ncol=3, frameon=False, fontsize=9, labelcolor=INK)
    provider = run["provider"]
    who = "fixed mock rules, not a language model" if provider == "mock" else f"provider {provider}"
    ax.set_title(f"Repair attempts on the {repair['attempted']} problems a scanner found ({who})",
                 loc="left", color=INK, fontsize=12)
    fig.tight_layout()
    fig.savefig(out, dpi=200, bbox_inches="tight")
    plt.close(fig)


def table(results: dict) -> str:
    rows = ["| Detector | Found | Missed | False alarms | Precision | Recall | F1 |", "|---|---|---|---|---|---|---|"]
    for key, label in DETECTORS:
        d = results["detectors"][key]
        rows.append(f"| {label} | {d['tp']} | {d['fn']} | {d['fp']} | {d['precision']:.1%} | {d['recall']:.1%} "
                    f"| {d['f1']:.1%} |")
    return "\n".join(rows)


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    run = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("docs/results")
    out.mkdir(parents=True, exist_ok=True)
    results = run["results"]
    detection_chart(results, run, out / "detection.png")
    repair_chart(results, run, out / "repair.png")
    print(table(results))
    print(f"\nrun {run['id']}, provider {run['provider']}, dataset sha256 {run['dataset']['sha256'][:12]}")


if __name__ == "__main__":
    main()

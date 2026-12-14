"""Export a project's results as HTML, JSON or CSV."""

import csv
import io
import json
from html import escape
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Issue, Project, Remediation, Severity, Snapshot, utcnow
from app.services.remediation import latest_finished_scan

DISCLAIMER = (
    "Scanner results are evidence, not proof of security. A fix marked verified means that the scanners "
    "no longer report the finding and report nothing new on the changed resources."
)


def build(session: Session, project: Project) -> dict[str, Any]:
    """Collect everything a report contains, for the project's current version."""
    snapshot = session.get(Snapshot, project.current_snapshot_id) if project.current_snapshot_id else None
    scan = latest_finished_scan(session, snapshot.id) if snapshot else None
    issues = list(session.scalars(select(Issue).where(Issue.scan_id == scan.id))) if scan else []
    issues.sort(key=lambda i: (Severity(i.severity).rank, i.file_path, i.start_line))
    remediations = session.scalars(
        select(Remediation).where(Remediation.project_id == project.id).order_by(Remediation.created_at)
    )
    return {
        "project": project.name,
        "description": project.description,
        "generated_at": utcnow().isoformat(timespec="seconds"),
        "version": snapshot.kind if snapshot else None,
        "scan": {
            "id": str(scan.id),
            "status": scan.status,
            "finished_at": scan.finished_at.isoformat(timespec="seconds") if scan.finished_at else None,
            "tools": [{"tool": r.tool, "version": r.version, "ok": r.ok} for r in scan.tool_runs],
        }
        if scan
        else None,
        "severity_counts": {s.value: sum(i.severity == s for i in issues) for s in Severity},
        "issues": [
            {
                "severity": i.severity,
                "title": i.title,
                "control": i.control_id,
                "resource": i.resource,
                "file": i.file_path,
                "line": i.start_line,
                "tools": i.tools,
                "rules": sorted({f"{f.tool}:{f.rule_id}" for f in i.findings}),
            }
            for i in issues
        ],
        "remediations": [
            {
                "status": r.status,
                "summary": r.summary,
                "issues": [i.title for i in r.issues],
                "provider": r.provider,
                "model": r.model,
                "mock": r.is_mock,
                "requested_by": r.requester.email,
                "reviewed_by": r.reviewer.email if r.reviewer else None,
                "reviewed_at": r.reviewed_at.isoformat(timespec="seconds") if r.reviewed_at else None,
                "verification": r.verification,
            }
            for r in remediations
        ],
        "comparison": snapshot.comparison if snapshot else None,
        "note": DISCLAIMER,
    }


def _csv_cell(value: object) -> str:
    """Stop spreadsheet programs from running a cell as a formula."""
    text = "; ".join(map(str, value)) if isinstance(value, list) else "" if value is None else str(value)
    return f"'{text}" if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


def _to_csv(data: dict[str, Any]) -> str:
    columns = ("severity", "title", "control", "resource", "file", "line", "tools", "rules")
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(columns)
    writer.writerows([_csv_cell(issue[c]) for c in columns] for issue in data["issues"])
    return buffer.getvalue()


_STYLE = """
body{font:15px/1.5 system-ui,sans-serif;color:#1a2332;max-width:1000px;margin:40px auto;padding:0 24px}
h1{font-size:26px;margin:0}h2{font-size:18px;margin:32px 0 8px}p{margin:6px 0}.muted{color:#5b6676}
table{border-collapse:collapse;width:100%;font-size:13px}th,td{text-align:left;vertical-align:top;padding:7px 10px;
border-bottom:1px solid #dde2e9}th{color:#5b6676;font-weight:600}td{overflow-wrap:anywhere}
.note{border-left:3px solid #8a94a3;padding:4px 12px;margin:20px 0}@media print{body{margin:0}tr{break-inside:avoid}}
"""


def _table(headers: list[str], rows: list[list[object]], empty: str = "") -> str:
    if not rows:
        return f"<p class=muted>{escape(empty)}</p>"
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{escape(str(c))}</td>" for c in row) + "</tr>" for row in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _comparison_html(comparison: dict[str, Any]) -> list[str]:
    labels = {
        "fixed": "Fixed",
        "unresolved": "Unresolved",
        "regressions": "New, medium severity or higher",
        "minor": "New, low severity",
        "unverified": "Could not be verified",
    }
    parts = [
        "<h2>Change compared with the previous version</h2>",
        _table(["Result", "Issues"], [[label, len(comparison[key])] for key, label in labels.items()]),
    ]
    if comparison["regressions"]:
        rows: list[list[object]] = [
            [r["severity"].capitalize(), r["title"], r["resource"], r["file_path"]] for r in comparison["regressions"]
        ]
        parts += ["<h2>New issues after the change</h2>", _table(["Severity", "Issue", "Resource", "File"], rows)]
    return parts


def _to_html(data: dict[str, Any]) -> str:
    scan = data["scan"]
    issues: list[list[object]] = [
        [i["severity"].capitalize(), i["title"], i["resource"], f"{i['file']}:{i['line']}", ", ".join(i["tools"])]
        for i in data["issues"]
    ]
    fixes: list[list[object]] = [
        [
            r["status"].capitalize(),
            r["summary"] or ", ".join(r["issues"]),
            f"{r['provider']} {r['model']}" + (" (mock, not AI)" if r["mock"] else ""),
            r["reviewed_by"] or "Not reviewed",
        ]
        for r in data["remediations"]
    ]
    parts = [
        f"<h1>{escape(data['project'])}</h1>",
        f"<p class=muted>CloudGuard AI security report, generated {escape(data['generated_at'])}</p>",
        f"<p>{escape(data['description'])}</p>",
    ]
    if scan:
        tools = ", ".join(f"{t['tool']} {t['version']}" + ("" if t["ok"] else " (failed)") for t in scan["tools"])
        finished = escape(scan["finished_at"] or "-")
        parts.append(f"<p>Scan {escape(scan['status'])} at {finished} with {escape(tools)}.</p>")
    else:
        parts.append("<p>No finished scan for the current version.</p>")
    parts += [
        f"<p class=note>{escape(data['note'])}</p>",
        "<h2>Open issues by severity</h2>",
        _table(["Severity", "Issues"], [[s.capitalize(), n] for s, n in data["severity_counts"].items()]),
    ]
    if data["comparison"]:
        parts += _comparison_html(data["comparison"])
    parts += [
        "<h2>Issues</h2>",
        _table(["Severity", "Issue", "Resource", "Location", "Reported by"], issues, "No open issues."),
        "<h2>Remediations</h2>",
        _table(["Status", "Summary", "Generated by", "Reviewed by"], fixes, "No fixes were requested."),
    ]
    return (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{escape(data["project"])} - security '
        f"report</title><style>{_STYLE}</style></head><body>{''.join(parts)}</body></html>"
    )


def render(data: dict[str, Any], kind: str) -> tuple[str, str]:
    """Return the document and its media type."""
    if kind == "json":
        return json.dumps(data, indent=2, ensure_ascii=False), "application/json"
    if kind == "csv":
        return _to_csv(data), "text/csv; charset=utf-8"
    return _to_html(data), "text/html; charset=utf-8"

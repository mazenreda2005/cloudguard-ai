"""Upload, scan, explain, fix, approve, apply, verify, revert."""

import io
import json
import zipfile
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db import session_scope
from app.models import Role
from app.services import audit

from .conftest import PatternScanner

API = "/api/v1"
MAIN = """resource "aws_db_instance" "db" {
  password            = "Winter-2024"
  publicly_accessible = true
}

resource "aws_security_group" "web" {
  ingress {
    cidr_blocks = ["0.0.0.0/0"]
  }
}
"""
Login = Callable[[Role], TestClient]
Work = Callable[[], None]


def upload(client: TestClient, content: str = MAIN) -> dict[str, str]:
    response = client.post(
        f"{API}/projects", data={"name": "Shop <b>"}, files=[("files", ("main.tf", content.encode()))]
    )
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


def get(client: TestClient, path: str) -> Any:
    response = client.get(f"{API}{path}")
    assert response.status_code == 200, response.text
    return response.json()


def ok(response: Any) -> Any:
    assert response.status_code < 300, response.text
    return response.json()


def fix_one(client: TestClient, work: Work, scan_id: str, control: str) -> Any:
    issue = next(i for i in get(client, f"/scans/{scan_id}")["issues"] if i["control_id"] == control)
    created = ok(client.post(f"{API}/remediations", json={"issue_ids": [issue["id"]]}))
    work()
    return get(client, f"/remediations/{created[0]['id']}")


def approve(client: TestClient, fix: Any) -> Any:
    return client.post(f"{API}/remediations/{fix['id']}/approve", json={"diff_sha256": fix["diff_sha256"]})


def test_full_workflow(login: Login, work: Work) -> None:
    client = login(Role.REVIEWER)
    project = upload(client)
    work()
    scan = get(client, f"/scans/{project['scan_id']}")
    assert scan["status"] == "completed"
    assert {i["control_id"] for i in scan["issues"]} == {"rds.public_access", "network.open_ingress"}

    issue = next(i for i in scan["issues"] if i["control_id"] == "rds.public_access")
    ok(client.post(f"{API}/issues/{issue['id']}/analyze"))
    work()
    detail = get(client, f"/issues/{issue['id']}")
    assert detail["analyses"][0]["status"] == "done"
    assert detail["analyses"][0]["is_mock"] is True
    assert detail["code"]["lines"][2].strip() == "publicly_accessible = true"

    fix = fix_one(client, work, project["scan_id"], "rds.public_access")
    assert fix["status"] == "proposed"
    assert fix["is_mock"] is True
    assert "+  publicly_accessible = false" in fix["diff"]
    assert (
        client.post(f"{API}/projects/{project['project_id']}/apply", json={"remediation_ids": [fix["id"]]}).status_code
        == 409
    )
    assert ok(approve(client, fix))["status"] == "approved"

    applied = ok(client.post(f"{API}/projects/{project['project_id']}/apply", json={"remediation_ids": [fix["id"]]}))
    work()
    result = get(client, f"/remediations/{fix['id']}")
    assert result["status"] == "verified", result
    comparison = get(client, f"/snapshots/{applied['snapshot_id']}/comparison")
    assert [len(comparison[k]) for k in ("fixed", "unresolved", "regressions", "unverified")] == [1, 1, 0, 0]

    before = get(client, f"/projects/{project['project_id']}")
    original, working = before["snapshots"]
    assert get(client, f"/snapshots/{original['id']}/files")[0]["content"] == MAIN
    assert "publicly_accessible = false" in get(client, f"/snapshots/{working['id']}/files")[0]["content"]

    after = ok(client.post(f"{API}/projects/{project['project_id']}/revert"))
    assert after["current_snapshot_id"] == original["id"]
    assert client.post(f"{API}/projects/{project['project_id']}/revert").status_code == 409

    actions = {e["action"] for e in get(client, "/audit?limit=200")["items"]}
    assert actions >= {
        "project.created", "scan.requested", "scan.finished", "issue.analysis_requested", "remediation.requested",
        "remediation.generated", "remediation.approved", "remediation.applied", "remediation.verified",
        "project.reverted", "login.succeeded",
    }  # fmt: skip
    assert get(client, "/audit/verify")["ok"] is True


def test_two_fixes_in_one_file_apply_together(login: Login, work: Work) -> None:
    client = login(Role.REVIEWER)
    project = upload(client)
    work()
    fixes = [fix_one(client, work, project["scan_id"], c) for c in ("rds.public_access", "network.open_ingress")]
    for fix in fixes:
        ok(approve(client, fix))
    applied = ok(
        client.post(f"{API}/projects/{project['project_id']}/apply", json={"remediation_ids": [f["id"] for f in fixes]})
    )
    work()
    assert len(get(client, f"/snapshots/{applied['snapshot_id']}/comparison")["fixed"]) == 2
    assert {get(client, f"/remediations/{f['id']}")["status"] for f in fixes} == {"verified"}


def test_failed_scanner_never_yields_a_verified_fix(login: Login, work: Work, scanner: PatternScanner) -> None:
    client = login(Role.REVIEWER)
    project = upload(client)
    work()
    fix = fix_one(client, work, project["scan_id"], "rds.public_access")
    ok(approve(client, fix))
    applied = ok(client.post(f"{API}/projects/{project['project_id']}/apply", json={"remediation_ids": [fix["id"]]}))
    scanner.broken = True
    work()
    assert get(client, f"/scans/{applied['id']}")["status"] == "failed"
    assert get(client, f"/remediations/{fix['id']}")["status"] == "applied"


def test_regression_is_reported(login: Login, work: Work, monkeypatch: pytest.MonkeyPatch) -> None:
    client = login(Role.REVIEWER)
    project = upload(client)
    work()
    fix = fix_one(client, work, project["scan_id"], "rds.public_access")
    ok(approve(client, fix))
    extra = (r"publicly_accessible\s*=\s*false", "NEW-RULE", PatternScanner.RULES[0][2])
    monkeypatch.setattr(PatternScanner, "RULES", (*PatternScanner.RULES, extra))
    ok(client.post(f"{API}/projects/{project['project_id']}/apply", json={"remediation_ids": [fix["id"]]}))
    work()
    result = get(client, f"/remediations/{fix['id']}")
    assert result["status"] == "regressed"
    assert result["verification"]["regressions"][0]["title"] == "NEW-RULE"


def test_approval_is_bound_to_the_reviewed_diff(login: Login, work: Work) -> None:
    client = login(Role.REVIEWER)
    project = upload(client)
    work()
    fix = fix_one(client, work, project["scan_id"], "rds.public_access")
    assert approve(client, fix | {"diff_sha256": "0" * 64}).status_code == 409
    ok(approve(client, fix))
    assert approve(client, fix).status_code == 409
    with session_scope() as session:
        session.execute(text("UPDATE remediations SET diff = diff || ' '"))
    response = client.post(f"{API}/projects/{project['project_id']}/apply", json={"remediation_ids": [fix["id"]]})
    assert response.status_code == 409
    assert "does not match the approved one" in response.json()["detail"]


def test_tampered_edits_are_not_applied(login: Login, work: Work) -> None:
    client = login(Role.REVIEWER)
    project = upload(client)
    work()
    fix = fix_one(client, work, project["scan_id"], "rds.public_access")
    ok(approve(client, fix))
    edits = [{"path": "main.tf", "old_text": "publicly_accessible = true", "new_text": "publicly_accessible = null"}]
    with session_scope() as session:
        session.execute(text("UPDATE remediations SET edits = CAST(:e AS jsonb)"), {"e": json.dumps(edits)})
    response = client.post(f"{API}/projects/{project['project_id']}/apply", json={"remediation_ids": [fix["id"]]})
    assert response.status_code == 409
    assert "different lines" in response.json()["detail"]


def test_four_eyes(login: Login, work: Work, settings_override: Callable[..., None]) -> None:
    author, other = login(Role.REVIEWER), login(Role.ADMIN)
    project = upload(author)
    work()
    fix = fix_one(author, work, project["scan_id"], "rds.public_access")
    settings_override(require_four_eyes=True)
    assert approve(author, fix).status_code == 409
    assert approve(other, fix).status_code == 200


def test_open_fix_blocks_a_second_request(login: Login, work: Work) -> None:
    client = login(Role.REVIEWER)
    project = upload(client)
    work()
    fix = fix_one(client, work, project["scan_id"], "rds.public_access")
    again = client.post(f"{API}/remediations", json={"issue_ids": [fix["issues"][0]["id"]]})
    assert again.status_code == 409
    ok(client.post(f"{API}/remediations/{fix['id']}/reject", json={"diff_sha256": fix["diff_sha256"], "note": "no"}))
    assert client.post(f"{API}/remediations", json={"issue_ids": [fix["issues"][0]["id"]]}).status_code == 202


def test_ai_review_merges_with_scanner_issues(login: Login, work: Work) -> None:
    client = login(Role.ANALYST)
    project = upload(client)
    work()
    ok(client.post(f"{API}/scans/{project['scan_id']}/ai-review"))
    work()
    scan = get(client, f"/scans/{project['scan_id']}")
    assert scan["ai_review_status"] == "done"
    ingress = next(i for i in scan["issues"] if i["control_id"] == "network.open_ingress")
    assert ingress["tools"] == ["ai", "trivy"]
    assert len(scan["issues"]) == 2
    assert client.post(f"{API}/scans/{project['scan_id']}/ai-review").status_code == 409


def test_reports_and_archive(login: Login, work: Work) -> None:
    client = login(Role.VIEWER)
    project = upload(login(Role.ANALYST))
    work()
    base = f"{API}/projects/{project['project_id']}/report"
    html = client.get(base).text
    assert "Shop &lt;b&gt;" in html
    assert "Shop <b>" not in html
    assert len(client.get(f"{base}?format=json").json()["issues"]) == 2
    assert client.get(f"{base}?format=csv").text.startswith("severity,title")
    assert client.get(f"{base}?format=exe").status_code == 422
    snapshot = get(client, f"/projects/{project['project_id']}")["current_snapshot_id"]
    archive = client.get(f"{API}/snapshots/{snapshot}/archive")
    assert zipfile.ZipFile(io.BytesIO(archive.content)).read("main.tf").decode() == MAIN


def test_overview_system_and_evaluation_listing(login: Login, work: Work) -> None:
    client = login(Role.ANALYST)
    upload(client)
    work()
    overview = get(client, "/overview")
    assert overview["open_issues"]["critical"] + overview["open_issues"]["high"] == 2
    assert overview["by_tool"] == [{"tool": "trivy", "count": 2}]
    assert get(client, "/system")["llm_is_mock"] is True
    assert get(client, "/evaluations") == []
    assert get(client, "/remediations") == []
    assert len(get(client, "/scans")) == len(get(client, "/projects")) == 1


def test_stored_files_and_audit_entries_cannot_change(login: Login, work: Work) -> None:
    upload(login(Role.ANALYST))
    statements = (
        "UPDATE snapshot_files SET content = 'x'",
        "UPDATE audit_log SET actor = 'x'",
        "DELETE FROM audit_log",
        "TRUNCATE audit_log",
    )
    for statement in statements:
        with pytest.raises(DBAPIError, match="is not allowed"), session_scope() as session:
            session.execute(text(statement))


def test_hash_chain_detects_tampering_by_a_database_owner(login: Login) -> None:
    client = login(Role.REVIEWER)
    upload(client)
    with session_scope() as session:
        session.execute(text("ALTER TABLE audit_log DISABLE TRIGGER ALL"))
        session.execute(text("UPDATE audit_log SET actor = 'someone-else' WHERE id = 2"))
        session.execute(text("ALTER TABLE audit_log ENABLE TRIGGER ALL"))
    with session_scope() as session:
        assert audit.verify_chain(session) == (1, 2)
    assert get(client, "/audit/verify") == {"ok": False, "checked": 1, "broken_at": 2}

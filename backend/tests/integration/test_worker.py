"""Evaluation through the job queue, token budget, failures and artifact storage."""

from collections.abc import Callable
from typing import Any

import boto3
import pytest
from fastapi.testclient import TestClient
from moto import mock_aws
from sqlalchemy import select

from app.ai import gateway
from app.ai.provider import LLMRequest, LLMResult, ProviderError
from app.ai.redaction import SecretLeakError
from app.ai.schemas import DetectionResult
from app.config import Settings, get_settings
from app.db import session_scope
from app.models import Job, JobStatus, LlmUsage, Role
from app.services import jobs
from app.storage.artifacts import LocalStore, S3Store, StorageError
from app.worker import run_once

from .conftest import PatternScanner
from .test_workflow import API, get, ok, upload

Login = Callable[[Role], TestClient]
Work = Callable[[], None]


def run_evaluation(client: TestClient, work: Work, monkeypatch: pytest.MonkeyPatch, include_ai: bool) -> Any:
    # The scan worker is a separate process; here it gets a turn whenever the evaluation waits for it.
    monkeypatch.setattr("app.evaluation.runner.time.sleep", lambda _: run_once(jobs.SCAN_QUEUE))
    monkeypatch.setattr("app.evaluation.runner.TOOLS", ("trivy",))
    run = ok(client.post(f"{API}/evaluations", json={"include_ai": include_ai}))
    assert client.post(f"{API}/evaluations", json={}).status_code == 409
    work()
    return get(client, f"/evaluations/{run['id']}")


def test_evaluation_with_the_mock_provider_is_labelled(
    login: Login, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = run_evaluation(login(Role.ANALYST), work, monkeypatch, include_ai=True)
    assert run["status"] == "done", run["error"]
    assert run["is_mock"] is True
    assert run["dataset"]["units"] == 82
    assert len(run["dataset"]["sha256"]) == 64
    results = run["results"]
    assert set(results["detectors"]) == {"trivy", "scanners", "ai", "scanners_and_ai"}
    repair = results["repair"]
    assert repair["attempted"] == sum(repair[k] for k in ("declined", "errored", "blocked", "applied")) > 0
    assert repair["attempted"] + repair["not_verifiable"] == 40
    assert repair["verified"] == sum(r["outcome"] == "verified" for r in repair["rows"]) > 0


def test_evaluation_refuses_to_report_with_a_broken_scanner(
    login: Login, work: Work, scanner: PatternScanner, monkeypatch: pytest.MonkeyPatch
) -> None:
    scanner.broken = True
    run = run_evaluation(login(Role.ANALYST), work, monkeypatch, include_ai=False)
    assert run["status"] == "failed"
    assert "would be misleading" in run["error"]
    assert run["results"] is None


def test_interrupted_evaluation_is_not_repeated(login: Login, work: Work) -> None:
    client = login(Role.ANALYST)
    run = ok(client.post(f"{API}/evaluations", json={"include_ai": True}))
    with session_scope() as session:
        assert jobs.claim(session, jobs.AI_QUEUE) is None, "an evaluation must not hold up explanations and fixes"
        assert jobs.claim(session, jobs.EVALUATION_QUEUE)
    with session_scope() as session:
        assert jobs.release_stale(session, jobs.EVALUATION_QUEUE, everything=True) == 1
    work()
    result = get(client, f"/evaluations/{run['id']}")
    assert result["status"] == "failed"
    assert "restarted" in result["error"]


class Failing:
    name, is_mock = "failing", False

    def __init__(self, error: Exception) -> None:
        self.error = error

    def model_for(self, tier: str) -> str:
        return "m"

    def complete(self, request: LLMRequest, schema: Any) -> Any:
        raise self.error


@pytest.mark.parametrize(
    ("error", "shown", "retried"),
    [
        (ProviderError("No quota."), "No quota.", False),
        (ProviderError("Busy.", retryable=True), "Busy.", True),
        (RuntimeError("password=hunter2"), "An internal error occurred", True),
    ],
)
def test_provider_failures(
    login: Login, work: Work, monkeypatch: pytest.MonkeyPatch, error: Exception, shown: str, retried: bool
) -> None:
    client = login(Role.ANALYST)
    project = upload(client)
    work()
    issue = get(client, f"/scans/{project['scan_id']}")["issues"][0]
    monkeypatch.setattr(gateway, "get_provider", lambda: Failing(error))
    ok(client.post(f"{API}/remediations", json={"issue_ids": [issue["id"]]}))
    work()

    def job_status(make_due: bool = False) -> str:
        with session_scope() as session:
            job = session.scalars(select(Job).where(Job.kind == "fix")).one()
            if make_due:
                job.run_after = job.created_at
            return job.status

    assert (job_status() == JobStatus.QUEUED) is retried
    for _ in range(2 if retried else 0):
        job_status(make_due=True)
        work()
    assert job_status() == JobStatus.FAILED
    fix = get(client, "/remediations")[0]
    assert fix["status"] == "failed"
    assert shown in fix["error"]
    assert "hunter2" not in fix["error"]


class Paid:
    name, is_mock = "paid", False

    def model_for(self, tier: str) -> str:
        return "m"

    def complete(self, request: LLMRequest, schema: Any) -> LLMResult[Any]:
        return LLMResult(DetectionResult(findings=[]), "m", 60, 40)


def test_token_budget_and_leak_check(db: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gateway, "get_settings", lambda: Settings(llm_daily_token_limit=150))
    request = LLMRequest(purpose="detect", system="s", prompt="p", mock_context={})
    gateway.call(Paid(), request, DetectionResult)
    gateway.call(Paid(), request, DetectionResult)
    with pytest.raises(ProviderError, match="daily limit"):
        gateway.call(Paid(), request, DetectionResult)
    with session_scope() as session:
        assert len(session.scalars(select(LlmUsage)).all()) == 2
    leaking = LLMRequest(purpose="detect", system="s", prompt="AKIAIOSFODNN7EXAMPLE", mock_context={})
    with pytest.raises(SecretLeakError):
        gateway.call(Paid(), leaking, DetectionResult)


def test_local_store(tmp_path: Any) -> None:
    store = LocalStore(str(tmp_path))
    store.put("a/b.json", b"{}", "application/json")
    assert (tmp_path / "a" / "b.json").read_bytes() == b"{}"
    for key in ("../x", "/x", "a/../../x", "a\\..\\x", ""):
        with pytest.raises(ValueError, match="invalid artifact key"):
            store.put(key, b"", "text/plain")


def test_s3_store(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(name, "testing")
    with mock_aws():
        client = boto3.client("s3", region_name="eu-north-1")
        client.create_bucket(Bucket="reports-test", CreateBucketConfiguration={"LocationConstraint": "eu-north-1"})
        store = S3Store(Settings(s3_bucket="reports-test"), client)
        assert store.put("r/x.json", b"{}", "application/json") == "s3://reports-test/cloudguard/r/x.json"
        stored = client.get_object(Bucket="reports-test", Key="cloudguard/r/x.json")
        assert (stored["Body"].read(), stored["ServerSideEncryption"]) == (b"{}", "AES256")
        with pytest.raises(StorageError):
            S3Store(Settings(s3_bucket="missing-bucket"), client).put("x", b"", "text/plain")


def test_export_endpoint(login: Login, work: Work, tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    client = login(Role.ANALYST)
    project = upload(client)
    work()
    monkeypatch.setattr("app.api.projects.get_store", lambda: LocalStore(str(tmp_path)))
    result = ok(client.post(f"{API}/projects/{project['project_id']}/exports"))
    assert result["backend"] == "local"
    assert len(result["locations"]) == len([p for p in tmp_path.rglob("*") if p.is_file()]) == 3


def test_settings_do_not_print_secrets() -> None:
    settings = Settings(anthropic_api_key="very-secret", database_url="postgresql://u:pw-secret@h/d")
    assert "very-secret" not in repr(settings)
    assert "pw-secret" not in repr(settings)
    assert get_settings().aws_region == "eu-north-1"

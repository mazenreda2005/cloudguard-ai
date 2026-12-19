"""Real API and PostgreSQL. Scanners and embeddings are replaced by small fakes."""

import os
import re
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.config import Settings, get_settings
from app.db import get_engine, get_session_factory, session_scope
from app.models import Role, Severity
from app.scanners.base import RawFinding
from app.services import accounts, jobs
from app.storage.artifacts import LocalStore

PASSWORD = "correct-horse-battery"
HEADERS = {"X-Requested-With": "cloudguard"}
TABLES = (
    "login_attempts, sessions, jobs, worker_heartbeats, llm_usage, knowledge_chunks, evaluation_runs, "
    "projects, snapshots, snapshot_files, scans, scanner_runs, issues, findings, analyses, remediations, "
    "remediation_issues, users"
)


@pytest.fixture(scope="session")
def _database() -> Iterator[None]:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set")
    os.environ["DATABASE_URL"] = url
    for cached in (get_settings, get_engine, get_session_factory):
        cached.cache_clear()
    command.upgrade(Config(str(Path(__file__).parents[2] / "alembic.ini")), "head")
    yield
    get_engine().dispose()


@pytest.fixture
def db(_database: None) -> Iterator[None]:
    with session_scope() as session:
        # The audit log refuses to be emptied, which is the point of it.
        session.execute(text("ALTER TABLE audit_log DISABLE TRIGGER ALL"))
        session.execute(text(f"TRUNCATE audit_log, {TABLES} RESTART IDENTITY CASCADE"))
        session.execute(text("ALTER TABLE audit_log ENABLE TRIGGER ALL"))
    return


class PatternScanner:
    """Finds two problems by pattern, so fixing the text really changes the result."""

    name = "trivy"
    broken = False
    RULES = (
        (r"publicly_accessible\s*=\s*true", "AWS-0180", Severity.CRITICAL),
        (r'cidr_blocks\s*=\s*\["0\.0\.0\.0/0"\]', "AWS-0107", Severity.CRITICAL),
    )

    def scan(self, source: Path, scratch: Path) -> list[RawFinding]:
        if self.broken:
            raise ValueError("scanner crashed")
        found = []
        for path in source.rglob("*.tf"):
            for number, line in enumerate(path.read_text().splitlines(), 1):
                found += [
                    RawFinding("trivy", rule, rule, "", severity, path.relative_to(source).as_posix(), number, number)
                    for pattern, rule, severity in self.RULES
                    if re.search(pattern, line)
                ]
        return found


class FakeEmbedder:
    def passages(self, texts: Sequence[str]) -> list[list[float]]:
        return [self.query(t) for t in texts]

    def query(self, text: str) -> list[float]:
        return [float(sum(map(ord, text[i::384])) % 97 + 1) for i in range(384)]


@pytest.fixture(autouse=True)
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> LocalStore:
    """Uploads, exports and evaluation results go to a fresh folder in every test."""
    local = LocalStore(str(tmp_path / "artifacts"))
    for target in ("app.storage.artifacts.get_store", "app.api.projects.get_store"):
        monkeypatch.setattr(target, lambda: local)
    return local


@pytest.fixture
def scanner(monkeypatch: pytest.MonkeyPatch) -> PatternScanner:
    fake = PatternScanner()
    monkeypatch.setattr("app.scanners.runner.build_scanners", lambda _: [fake])
    monkeypatch.setattr("app.scanners.runner._version", lambda _: "1.0")
    return fake


@pytest.fixture
def work(db: None, scanner: PatternScanner, monkeypatch: pytest.MonkeyPatch) -> Callable[[], None]:
    """Run every queued job in this process, as the two workers would."""
    from app.worker import run_once

    monkeypatch.setattr("app.rag.embeddings.get_embedder", FakeEmbedder)

    def run() -> None:
        while run_once(jobs.SCAN_QUEUE) or run_once(jobs.AI_QUEUE) or run_once(jobs.EVALUATION_QUEUE):
            pass

    return run


@pytest.fixture
def app(db: None) -> object:
    from app.main import create_app

    return create_app()


@pytest.fixture
def login(app: object) -> Callable[[Role], TestClient]:
    def make(role: Role) -> TestClient:
        email = f"{role.value}@example.com"
        with session_scope() as session:
            accounts.create_user(session, email, PASSWORD, role, "test")
        client = TestClient(app, headers=HEADERS)  # type: ignore[arg-type]
        assert client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200
        return client

    return make


@pytest.fixture
def settings_override(app: object) -> Iterator[Callable[..., None]]:
    def apply(**changes: object) -> None:
        app.dependency_overrides[get_settings] = lambda: Settings(**changes)  # type: ignore[attr-defined]

    yield apply
    app.dependency_overrides.clear()  # type: ignore[attr-defined]

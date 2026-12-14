"""Parsers against real scanner output (tests/fixtures), and grouping into issues."""

from pathlib import Path

import pytest

from app.iac.blocks import BlockIndex
from app.models import Severity
from app.scanners.base import RawFinding, ScannerError, relative_to
from app.scanners.checkov import parse_checkov
from app.scanners.controls import TOOLS, get_catalogue
from app.scanners.kics import parse_kics
from app.scanners.normalize import group_findings
from app.scanners.runner import find_suppressions, scan_files
from app.scanners.trivy import parse_trivy

FIXTURES = Path(__file__).parents[1] / "fixtures"
SOURCE = Path("/tmp/src")
PATH = "tf08-rds-weak/main.tf"
PARSERS = {"checkov": parse_checkov, "kics": parse_kics, "trivy": parse_trivy}


def load(tool: str) -> list[RawFinding]:
    return PARSERS[tool]((FIXTURES / f"{tool}.json").read_text(encoding="utf-8"), SOURCE)


@pytest.mark.parametrize("tool", TOOLS)
def test_parser_reads_real_output(tool: str) -> None:
    findings = load(tool)
    assert len(findings) >= 5
    assert {f.file_path for f in findings} == {PATH}
    assert all(f.title and f.rule_id and 1 <= f.start_line <= f.end_line for f in findings)


@pytest.mark.parametrize("tool", TOOLS)
def test_parser_never_stores_the_secret_it_found(tool: str) -> None:
    assert "Winter-Orders-2024" not in repr(load(tool))


@pytest.mark.parametrize("tool", TOOLS)
def test_parser_rejects_invalid_json(tool: str) -> None:
    with pytest.raises(ScannerError):
        PARSERS[tool]("not json", SOURCE)


def test_findings_from_three_tools_become_one_issue() -> None:
    text = 'resource "aws_db_instance" "orders" {\n' + "  a = 1\n" * 11 + "}\n"
    findings = [f for tool in TOOLS for f in load(tool)]
    issues = {g.control_id: g for g in group_findings(findings, BlockIndex({PATH: text})) if g.control_id}
    assert issues["rds.public_access"].tools == ["checkov", "kics", "trivy"]
    assert issues["rds.public_access"].resource == "aws_db_instance.orders"
    assert issues["rds.public_access"].severity == get_catalogue().controls["rds.public_access"].severity


@pytest.mark.parametrize(
    "reported",
    ["/tmp/src/a/main.tf", "../src/a/main.tf", "src/a/main.tf", "a/main.tf", "/a/main.tf", "./a/main.tf"],
)
def test_relative_to(reported: str) -> None:
    assert relative_to(SOURCE, reported) == "a/main.tf"


class FakeScanner:
    name = "fake"

    def __init__(self, result: list[RawFinding] | Exception) -> None:
        self.result = result

    def scan(self, source: Path, scratch: Path) -> list[RawFinding]:
        if isinstance(self.result, Exception):
            raise self.result
        assert (source / "main.tf").read_text() == "# x\n"
        return self.result


def finding(path: str = "main.tf", rule: str = "R1", line: int = 1, tool: str = "trivy") -> RawFinding:
    return RawFinding(
        tool=tool, rule_id=rule, title=rule, description="", severity=Severity.HIGH, file_path=path, start_line=line,
        end_line=line,
    )  # fmt: skip


@pytest.fixture(autouse=True)
def _versions(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.scanners.runner._version", lambda _: "1.0")


def test_one_failing_scanner_does_not_hide_the_others() -> None:
    good, bad = FakeScanner([finding()]), FakeScanner(ScannerError("boom"))
    findings, runs = scan_files({"main.tf": "# x\n"}, [good, bad])
    assert len(findings) == 1
    assert [(r.ok, r.error) for r in runs] == [(True, None), (False, "boom")]


def test_finding_in_unknown_file_fails_the_scanner() -> None:
    findings, runs = scan_files({"main.tf": "# x\n"}, [FakeScanner([finding("../source/main.tf")])])
    assert findings == []
    assert not runs[0].ok


def test_suppression_comments_are_reported() -> None:
    files = {"a.tf": "#checkov:skip=CKV_AWS_20:ok\n", "b.tf": "x = 1\n# kics-scan ignore\n", "c.tf": "# fine\n"}
    assert [(f.file_path, f.start_line) for f in find_suppressions(files)] == [("a.tf", 1), ("b.tf", 2)]


def test_issue_key_ignores_line_numbers_but_not_folders() -> None:
    block = 'resource "aws_s3_bucket" "a" {}\n'
    one = group_findings([finding(line=1)], BlockIndex({"main.tf": block}))[0]
    moved = group_findings([finding(line=3)], BlockIndex({"main.tf": "\n\n" + block}))[0]
    other = group_findings([finding("mod/main.tf")], BlockIndex({"mod/main.tf": block}))[0]
    assert one.key == moved.key
    assert one.key != other.key


def test_catalogue_is_consistent() -> None:
    catalogue = get_catalogue()
    assert len(catalogue.controls) > 40
    assert catalogue.control_for("ai", "s3.versioning", "") == catalogue.controls["s3.versioning"]
    assert catalogue.control_for("trivy", "nope", "nope") is None

import io
import stat
import zipfile

import pytest

from app.config import Settings
from app.services.ingest import UploadError, ingest, safe_path

TF = b'resource "aws_s3_bucket" "a" {}\n'
SETTINGS = Settings()


def make_zip(entries: dict[str, bytes], symlink: str | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
        if symlink:
            info = zipfile.ZipInfo(symlink)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, "/etc/passwd")
    return buffer.getvalue()


def test_files_and_zip_are_read() -> None:
    assert ingest([("main.tf", TF)], SETTINGS) == {"main.tf": TF.decode()}
    archive = make_zip({"repo/main.tf": TF, "repo/README.md": b"x", "repo/.git/config": b"x"})
    assert ingest([("repo.zip", archive)], SETTINGS) == {"main.tf": TF.decode()}


def test_line_endings_and_bom_are_normalized() -> None:
    assert ingest([("a.tf", b"\xef\xbb\xbf" + TF.replace(b"\n", b"\r\n"))], SETTINGS) == {"a.tf": TF.decode()}


@pytest.mark.parametrize(
    "name",
    [
        "../a.tf",
        "/etc/a.tf",
        "a/../../b.tf",
        "C:\\a.tf",
        "..\\a.tf",
        "a\x00.tf",
        "-rf.tf",
        ".hidden.tf",
        "a/ /b.tf",
        "",
    ],
)
def test_unsafe_paths_are_rejected(name: str) -> None:
    with pytest.raises(UploadError):
        safe_path(name)


@pytest.mark.parametrize(
    ("uploads", "message"),
    [
        ([("a.zip", make_zip({"../evil.tf": TF}))], "not allowed"),
        ([("a.zip", make_zip({"a.tf": TF}, symlink="link.tf"))], "Symbolic links"),
        ([("a.zip", make_zip({"b.zip": b"x"}))], "Nested"),
        ([("a.zip", make_zip({"a.tf": b"#" + b"0" * 400_000}))], "compression ratio"),
        ([("a.zip", make_zip({"a.tf": b"#" * 600_000}))], "per-file limit"),
        ([("a.zip", b"not a zip")], "damaged"),
        ([("run.sh", b"rm -rf /")], "not supported"),
        ([("a.tf", b"\xff\xfe\x00")], "UTF-8"),
        ([("a.tf", b"#\x00")], "not a text file"),
        ([("a.tf", b'resource "x" {')], "could not be parsed"),
        ([("a.tf", TF), ("A.tf", TF)], "more than once"),
        ([("a.yaml", b"a: 1\n")], "no Kubernetes"),
        ([], "No Terraform"),
        ([(f"f{i}.tf", TF) for i in range(201)], "more than 200"),
        ([(f"f{i}.tf", b"#" * 500_000) for i in range(12)], "total size"),
    ],
)
def test_bad_uploads(uploads: list[tuple[str, bytes]], message: str) -> None:
    with pytest.raises(UploadError, match=message):
        ingest(uploads, SETTINGS)

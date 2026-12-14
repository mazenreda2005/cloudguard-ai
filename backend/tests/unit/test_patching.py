import pytest

from app.ai.schemas import Edit
from app.services.patching import build_patch, touched_resources

MAIN = """resource "aws_s3_bucket" "a" {
  bucket = "a"
}

resource "aws_security_group" "web" {
  ingress {
    cidr_blocks = ["10.0.0.0/8"]
  }
}
"""
K8S = "kind: Pod\nmetadata:\n  name: a\nspec:\n  containers:\n  - image: nginx:1.27\n"
FILES = {"main.tf": MAIN, "pod.yaml": K8S}


def errors(old: str, new: str, path: str = "main.tf") -> str:
    return " ".join(build_patch(FILES, [Edit(path=path, old_text=old, new_text=new)]).errors)


def test_good_patch_produces_a_diff() -> None:
    new = '  bucket = "a"\n}\n\nresource "aws_s3_bucket_versioning" "a" {\n  bucket = aws_s3_bucket.a.id\n}'
    patch = build_patch(FILES, [Edit(path="main.tf", old_text='  bucket = "a"\n}', new_text=new)])
    assert patch.errors == []
    assert patch.diff.startswith("--- a/main.tf\n+++ b/main.tf\n")
    assert patch.files["pod.yaml"] == K8S
    assert touched_resources(FILES, patch.files) == {("", "aws_s3_bucket_versioning.a"), ("", "aws_s3_bucket.a")}


B = '  bucket = "a"\n}'


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("missing", "x", "was not found"),
        ("\n}", "\n}", "occurs 2 times"),
        ("  ", "", "no text"),
        (B, B, "does not change"),
        (B, '  bucket = "a"', "no longer parses"),
        (MAIN[: MAIN.index("}") + 2], "", "Removes or renames"),
        ('"aws_s3_bucket" "a"', '"aws_s3_bucket" "b"', "Removes or renames"),
        (B, '  bucket = "a"\n  count = 0\n}', "count to zero"),
        ("10.0.0.0/8", "0.0.0.0/0", "whole internet"),
        ("10.0.0.0/8", "0.0.0.0/1", "whole internet"),
        (B, B + '\nmodule "m" {\n  source = "evil/x"\n}', "not allowed in a fix"),
        (B, B + '\nprovider "aws" {\n}', "not allowed in a fix"),
        (B, B + '\nresource "null_resource" "x" {\n}', "can run code"),
        (B, B + '\ndata "external" "x" {\n  program = ["sh"]\n}', "can run code"),
        (B, '  bucket = "a"\n  provisioner "local-exec" {\n    command = "id"\n  }\n}', "provisioner"),
        (B, '  bucket = "a" #checkov:skip=CKV_AWS_18\n}', "hides scanner findings"),
        (B, '  bucket = "a"\n  policy = "{\\"Action\\": \\"*\\"}"\n}', "wildcard IAM"),
        (B, B + '\ndata "aws_iam_policy_document" "x" {\n  statement {\n    actions = ["*"]\n  }\n}', "wildcard IAM"),
        (B, '  bucket = "a"\n  password = "Abcdefg123"\n}', "secret into the code"),
        (B, '  bucket = "__REDACTED_1__"\n}', "placeholder"),
        (B, B + "\n# x" * 500, "lines; the limit"),
    ],
)
def test_guardrails(old: str, new: str, message: str) -> None:
    assert message in errors(old, new)


def test_unknown_file_and_changed_image_are_blocked() -> None:
    assert "not part of the request" in errors("x", "y", "other.tf")
    assert "image repository" in errors("nginx:1.27", "evil/nginx:1.27", "pod.yaml")
    assert errors("nginx:1.27", "nginx:1.27@sha256:" + "a" * 64, "pod.yaml") == ""


def test_removing_open_access_is_allowed() -> None:
    files = {"main.tf": MAIN.replace("10.0.0.0/8", "0.0.0.0/0")}
    assert build_patch(files, [Edit(path="main.tf", old_text="0.0.0.0/0", new_text="10.0.0.0/8")]).errors == []

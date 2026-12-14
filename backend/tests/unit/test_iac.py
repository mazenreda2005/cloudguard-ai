from app.iac.blocks import BlockIndex, terraform_blocks
from app.iac.syntax import syntax_error

S3 = """# comment with { brace
resource "aws_s3_bucket" "logs" {
  bucket = "x-${var.env == "prod" ? "}" : "{"}"
  policy = <<EOT
{ "unbalanced": "{{{"
EOT
}

resource "aws_s3_bucket_versioning" "v" {
  bucket = aws_s3_bucket.logs.id
}
"""


def test_terraform_blocks_survive_braces_in_strings_comments_and_heredocs() -> None:
    blocks = terraform_blocks("main.tf", S3)
    assert [(b.address, b.start_line, b.end_line) for b in blocks] == [
        ("aws_s3_bucket.logs", 2, 7),
        ("aws_s3_bucket_versioning.v", 9, 11),
    ]


def test_helper_resolves_to_the_bucket_it_configures() -> None:
    index = BlockIndex({"main.tf": S3})
    helper = index.at("main.tf", 10)
    assert helper
    assert index.primary(helper).address == "aws_s3_bucket.logs"
    bucket = index.get("", "aws_s3_bucket.logs")
    assert bucket
    assert index.helpers_of(bucket) == [helper]


def test_same_address_in_two_folders_stays_separate() -> None:
    index = BlockIndex({"a/main.tf": S3, "b/main.tf": S3})
    helper = index.at("b/main.tf", 10)
    assert helper
    assert index.primary(helper).file_path == "b/main.tf"


def test_kubernetes_documents() -> None:
    text = (
        "apiVersion: v1\nkind: Pod\nmetadata:\n  name: one\n---\nkind: Service\nmetadata:\n  labels: {}\n  name: two\n"
    )
    index = BlockIndex({"k.yaml": text})
    assert {a for _, a in index.resources()} == {"Pod.one", "Service.two"}
    block = index.at("k.yaml", 7)
    assert block
    assert block.address == "Service.two"


def test_syntax_errors() -> None:
    assert syntax_error("a.tf", S3) is None
    assert syntax_error("a.tf", 'resource "a" "b" {')
    assert syntax_error("a.yaml", "a: 1\n---\nb: 2\n") is None
    assert syntax_error("a.yaml", "a: 1\na: 2\n")
    assert syntax_error("a.yaml", "a: !!python/object/apply:os.system ['id']")

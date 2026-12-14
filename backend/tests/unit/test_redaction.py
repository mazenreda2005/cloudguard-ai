import pytest

from app.ai.redaction import Redactor, SecretLeakError, assert_no_secrets, count_secrets

SECRETS = [
    ('password = "Winter-2024"', "Winter-2024"),
    ("db_password: hunter2hunter", "hunter2hunter"),
    ('variable "db_password" {\n  type = string\n  default = "Sup3rSecret!"\n}', "Sup3rSecret!"),
    ('environment {\n variables = {\n  API_KEY = "abc123def456"\n }\n}', "abc123def456"),
    ("env:\n- name: DB_PASSWORD\n  value: s3cr3t-value\n", "s3cr3t-value"),
    ('{ "name": "API_TOKEN", "value": "tok-998877" }', "tok-998877"),
    ("kind: Secret\ndata:\n  config: c2VjcmV0LXZhbHVl\n", "c2VjcmV0LXZhbHVl"),
    ('url = "postgres://app:p4ssw0rd@db:5432/x"', "p4ssw0rd"),
    ("# key AKIAIOSFODNN7EXAMPLE here", "AKIAIOSFODNN7EXAMPLE"),
    ("x = <<E\n-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----\nE", "MIIabc"),
    ("private_key = <<EOT\nline-one-secret\nEOT\n", "line-one-secret"),
    ('token = "ghp_' + "a" * 36 + '"', "ghp_" + "a" * 36),
]


@pytest.mark.parametrize(("text", "secret"), SECRETS)
def test_secret_is_removed_and_restored(text: str, secret: str) -> None:
    redactor = Redactor()
    redacted = redactor.redact(text)
    assert secret not in redacted
    assert "__REDACTED_1__" in redacted
    assert redactor.restore(redacted) == text


@pytest.mark.parametrize(
    "text",
    [
        "password = var.db_password",
        'password = "${var.db_password}"',
        "password = random_password.db.result",
        "manage_master_user_password = true",
        'kms_master_key_id = "alias/aws/sns"',
        'bucket = "my-logs"',
        "enable_key_rotation = true",
        'password = ""',
    ],
)
def test_references_and_settings_are_kept(text: str) -> None:
    assert Redactor().redact(text) == text
    assert count_secrets(text) == 0


def test_same_value_gets_the_same_placeholder_across_files() -> None:
    redactor = Redactor()
    assert redactor.redact('password = "abcdef"') == redactor.redact('password = "abcdef"')
    assert redactor.count == 1


def test_leak_check_fails_closed() -> None:
    with pytest.raises(SecretLeakError):
        assert_no_secrets("AKIAIOSFODNN7EXAMPLE")
    assert_no_secrets("nothing here")

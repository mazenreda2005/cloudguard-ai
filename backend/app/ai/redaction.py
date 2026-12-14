"""Remove secrets before any text leaves for an LLM provider.

Placeholders are stable within one request, so edits the model returns can be
mapped back to the original text without the model ever seeing the values.
"""

import re
from dataclasses import dataclass, field

_NAME = (
    r"(?:pass(?:word|wd|phrase)?|pwd|secret(?:_?(?:key|string|value|access_key))?|token|api_?key|"
    r"access_?key(?:_?id)?|private_?key|client_?secret|credentials?|auth_?key|connection_?string)"
)
_SECRET_KEY = rf"[\w.-]*{_NAME}"
# Values that are references, flags or empty, and therefore not secrets.
_NOT_SECRET = re.compile(
    r"^(?:$|true|false|null|none|\d{1,3}|(?:var|local|data|module|each|random_\w+|aws_\w+|azurerm_\w+)\..*|"
    r"\$\{[^}]*\}|\{\{.*\}\}|alias/.*|arn:aws[\w-]*:(?:kms|secretsmanager|ssm):.*|__REDACTED_\d+__)$",
    re.I | re.S,
)

# High-confidence formats, recognizable without a key name.
KNOWN_FORMATS = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"
    r"|\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"
    r"|\bgh[pousr]_[A-Za-z0-9]{36,}\b|\bgithub_pat_\w{40,}\b|\bglpat-[\w-]{20,}"
    r"|\bxox[abprs]-[A-Za-z0-9-]{10,}"
    r"|\bsk-[A-Za-z0-9_-]{20,}\b|\bAIza[\w-]{35}\b"
    r"|\beyJ[\w-]{8,}\.eyJ[\w-]{8,}\.[\w-]{8,}",
    re.S,
)
_URL_CREDENTIALS = re.compile(r"(?<=://)[^\s:/@\"']+:([^\s@/\"']{3,})(?=@)")
_QUOTED = re.compile(rf'(?i)(?<![\w.-])("?{_SECRET_KEY}"?\s*[=:]\s*)(["\'])((?:\\.|(?!\2)[^\\\n])*)\2')
_BARE = re.compile(rf"(?im)^([ \t]*(?:-[ \t]+)?(?:export[ \t]+)?{_SECRET_KEY}[ \t]*[=:][ \t]*)([^\s\"'#{{\[|>][^\s#]*)")
_HEREDOC = re.compile(
    rf"(?im)^([ \t]*{_SECRET_KEY}[ \t]*=[ \t]*<<-?[ \t]*(\w+)[ \t]*\n)(.*?)(?=^[ \t]*\2[ \t]*$)", re.S | re.M
)
_NAME_VALUE = re.compile(
    rf"(?i)(\"?name\"?\s*[=:]\s*[\"']?{_SECRET_KEY}[\"']?\s*,?\s*\"?value\"?\s*[=:]\s*)([\"']?)([^\s\"',}}]+|(?<=[\"'])[^\"'\n]+)\2"
)
_VARIABLE_DEFAULT = re.compile(rf'(?i)(variable\s+"{_SECRET_KEY}"\s*\{{[^}}]*?\bdefault\s*=\s*)(")((?:\\.|[^"\\\n])*)"')
_K8S_SECRET_DOC = re.compile(r"(?m)^kind:\s*[\"']?Secret[\"']?\s*$")
_K8S_SECRET_SECTION = re.compile(r"(?m)^(data|stringData):[ \t]*\n((?:[ \t]+.*(?:\n|$))+)")
_K8S_SECRET_VALUE = re.compile(r"(?m)^([ \t]+[\w.-]+:[ \t]*)([^\s|>].*)$")


class SecretLeakError(RuntimeError):
    """A prompt still contained something that looks like a secret. Nothing was sent."""


@dataclass
class Redactor:
    """Redacts several texts with one shared set of placeholders."""

    _by_value: dict[str, str] = field(default_factory=dict)

    @property
    def count(self) -> int:
        return len(self._by_value)

    def _placeholder(self, value: str) -> str:
        if _NOT_SECRET.match(value.strip()):
            return value
        return self._by_value.setdefault(value, f"__REDACTED_{len(self._by_value) + 1}__")

    def redact(self, text: str) -> str:
        text = KNOWN_FORMATS.sub(lambda m: self._placeholder(m[0]), text)
        text = _URL_CREDENTIALS.sub(lambda m: m[0].removesuffix(m[1]) + self._placeholder(m[1]), text)
        if _K8S_SECRET_DOC.search(text):
            text = "---".join(self._redact_secret_doc(doc) for doc in text.split("---"))
        text = _HEREDOC.sub(lambda m: m[1] + self._placeholder(m[3].rstrip("\n")) + "\n", text)
        text = _VARIABLE_DEFAULT.sub(lambda m: f"{m[1]}{m[2]}{self._placeholder(m[3])}{m[2]}", text)
        text = _NAME_VALUE.sub(lambda m: f"{m[1]}{m[2]}{self._placeholder(m[3])}{m[2]}", text)
        text = _QUOTED.sub(lambda m: f"{m[1]}{m[2]}{self._placeholder(m[3])}{m[2]}", text)
        return _BARE.sub(lambda m: m[1] + self._placeholder(m[2]), text)

    def _redact_secret_doc(self, document: str) -> str:
        if not _K8S_SECRET_DOC.search(document):
            return document
        return _K8S_SECRET_SECTION.sub(
            lambda s: f"{s[1]}:\n" + _K8S_SECRET_VALUE.sub(lambda m: m[1] + self._placeholder(m[2]), s[2]), document
        )

    def restore(self, text: str) -> str:
        """Put original values back into text the model returned."""
        for value, placeholder in self._by_value.items():
            text = text.replace(placeholder, value)
        return text


def assert_no_secrets(text: str) -> None:
    """Last check before sending. Fails closed."""
    if KNOWN_FORMATS.search(text):
        raise SecretLeakError("The request was not sent because a possible secret was still present after redaction.")


def count_secrets(text: str) -> int:
    redactor = Redactor()
    redactor.redact(text)
    return redactor.count

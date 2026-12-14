"""Providers (request shape and error handling, no network) and the AI tasks."""

import json
from types import SimpleNamespace
from typing import Any

import anthropic
import boto3
import httpx
import pytest
from botocore.stub import ANY, Stubber

from app.ai import gateway
from app.ai.anthropic_provider import AnthropicProvider
from app.ai.bedrock import BedrockProvider
from app.ai.mock import RULES, MockProvider
from app.ai.openai_compatible import OpenAICompatibleProvider
from app.ai.provider import LLMRequest, LLMResult, ProviderError
from app.ai.schemas import DetectedIssue, DetectionResult, Edit, FixProposal
from app.config import Settings
from app.rag.corpus import default_corpus_dir, load_corpus
from app.rag.retrieve import Passage
from app.scanners.controls import get_catalogue
from app.services.ai_tasks import analyze, cited, detect, propose_fix

REQUEST = LLMRequest(purpose="detect", system="s", prompt="p", mock_context={})
ANSWER = '{"findings": []}'
PASSAGE = Passage("T", "https://example.com", "c", 1.0)


# --- providers --------------------------------------------------------------


def bedrock(stubbed: Any) -> BedrockProvider:
    client = boto3.client("bedrock-runtime", region_name="eu-north-1", aws_access_key_id="x", aws_secret_access_key="x")
    stubber = Stubber(client)
    stubbed(stubber)
    stubber.activate()
    return BedrockProvider(Settings(), client)


def converse_response(text: str, stop: str = "end_turn") -> dict[str, Any]:
    content = [{"reasoningContent": {"reasoningText": {"text": "thinking"}}}, {"text": text}]
    return {
        "output": {"message": {"role": "assistant", "content": content}},
        "stopReason": stop,
        "usage": {"inputTokens": 10, "outputTokens": 5, "totalTokens": 15},
        "metrics": {"latencyMs": 1},
    }


def test_bedrock_request_is_valid_for_the_service_model() -> None:
    expected = {
        "modelId": "eu.anthropic.claude-haiku-5-5",
        "system": [{"text": "s"}],
        "messages": [{"role": "user", "content": [{"text": "p"}]}],
        "inferenceConfig": {"maxTokens": 16000},
        "outputConfig": ANY,
    }
    provider = bedrock(lambda s: s.add_response("converse", converse_response(ANSWER), expected))
    result = provider.complete(REQUEST, DetectionResult)
    assert (result.value.findings, result.input_tokens, result.output_tokens) == ([], 10, 5)


@pytest.mark.parametrize(
    ("code", "retryable"), [("ThrottlingException", True), ("AccessDeniedException", False), ("Other", False)]
)
def test_bedrock_errors(code: str, retryable: bool) -> None:
    provider = bedrock(lambda s: s.add_client_error("converse", code))
    with pytest.raises(ProviderError) as caught:
        provider.complete(REQUEST, DetectionResult)
    assert caught.value.retryable is retryable


@pytest.mark.parametrize(
    ("text", "stop"), [(ANSWER, "max_tokens"), ("", "guardrail_intervened"), ("no json", "end_turn")]
)
def test_bedrock_unusable_answers(text: str, stop: str) -> None:
    provider = bedrock(lambda s: s.add_response("converse", converse_response(text, stop)))
    with pytest.raises(ProviderError):
        provider.complete(REQUEST, DetectionResult)


class FakeMessages:
    def __init__(self, outcome: Any) -> None:
        self.outcome, self.sent = outcome, {}

    def parse(self, **kwargs: Any) -> Any:
        self.sent = kwargs
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def anthropic_response(stop: str = "end_turn") -> SimpleNamespace:
    return SimpleNamespace(
        stop_reason=stop, parsed_output=DetectionResult(findings=[]), model="claude-haiku-5-5",
        usage=SimpleNamespace(input_tokens=3, output_tokens=4),
    )  # fmt: skip


def test_anthropic_provider() -> None:
    messages = FakeMessages(anthropic_response())
    provider = AnthropicProvider(Settings(), SimpleNamespace(messages=messages))  # type: ignore[arg-type]
    result = provider.complete(REQUEST, DetectionResult)
    assert (result.model, result.input_tokens, result.output_tokens) == ("claude-haiku-5-5", 3, 4)
    assert messages.sent["max_tokens"] == 16000
    for stop in ("refusal", "max_tokens"):
        messages.outcome = anthropic_response(stop)
        with pytest.raises(ProviderError):
            provider.complete(REQUEST, DetectionResult)
    messages.outcome = anthropic.APIConnectionError(request=SimpleNamespace())  # type: ignore[arg-type]
    with pytest.raises(ProviderError) as caught:
        provider.complete(REQUEST, DetectionResult)
    assert caught.value.retryable


def test_anthropic_needs_a_key() -> None:
    with pytest.raises(ProviderError, match="ANTHROPIC_API_KEY"):
        AnthropicProvider(Settings(anthropic_api_key=None))


def openai(handler: Any) -> OpenAICompatibleProvider:
    client = httpx.Client(transport=httpx.MockTransport(handler), base_url="http://llm/v1/")
    return OpenAICompatibleProvider(Settings(openai_base_url="http://llm/v1", llm_model="m"), client)


def test_openai_compatible_provider() -> None:
    def ok(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert request.url.path == "/v1/chat/completions"
        assert body["response_format"]["json_schema"]["schema"]["additionalProperties"] is False
        choice = {"finish_reason": "stop", "message": {"content": f"```json\n{ANSWER}\n```"}}
        return httpx.Response(200, json={"choices": [choice], "usage": {"prompt_tokens": 1, "completion_tokens": 2}})

    assert openai(ok).complete(REQUEST, DetectionResult).output_tokens == 2
    for response, retryable in (
        (httpx.Response(503), True),
        (httpx.Response(400), False),
        (httpx.Response(200, json={}), False),
    ):
        with pytest.raises(ProviderError) as caught:
            openai(lambda _, r=response: r).complete(REQUEST, DetectionResult)
        assert caught.value.retryable is retryable


# --- tasks ------------------------------------------------------------------


class Scripted:
    """A provider that is not a mock, returns fixed answers and records prompts."""

    name, is_mock = "scripted", False

    def __init__(self, *answers: Any) -> None:
        self.answers, self.requests = list(answers), []

    def model_for(self, tier: str) -> str:
        return tier

    def complete(self, request: LLMRequest, schema: Any) -> LLMResult[Any]:
        self.requests.append(request)
        return LLMResult(self.answers.pop(0), self.model_for(request.tier), 7, 3)


@pytest.fixture(autouse=True)
def _no_database(monkeypatch: pytest.MonkeyPatch) -> None:
    def call(provider: Any, request: LLMRequest, schema: Any) -> Any:
        gateway.assert_no_secrets(f"{request.system}\n{request.prompt}")
        return provider.complete(request, schema)

    monkeypatch.setattr("app.services.ai_tasks.gateway.call", call)


FILES = {
    "main.tf": 'resource "aws_db_instance" "db" {\n  password = "Winter-2024"\n  publicly_accessible = true\n}\n',
    "other/x.tf": 'resource "aws_sns_topic" "t" {}\n',
}
TARGET = SimpleNamespace(
    title="Public", severity="high", control_id="rds.public_access", file_path="main.tf",
    resource="aws_db_instance.db", start_line=3, tools=["trivy"],
)  # fmt: skip


def retriever(query: str, controls: set[str]) -> list[Passage]:
    assert controls == {"rds.public_access"}
    return [PASSAGE]


def proposal(old: str, new: str, can_fix: bool = True) -> FixProposal:
    edits = [Edit(path="main.tf", old_text=old, new_text=new)] if can_fix else []
    return FixProposal(can_fix=can_fix, summary="s", rationale="r", side_effects="n", edits=edits, source_ids=[1, 9])


def test_fix_prompt_has_no_secret_and_edits_are_restored() -> None:
    provider = Scripted(
        proposal(
            'password = "__REDACTED_1__"\n  publicly_accessible = true',
            'password = "__REDACTED_1__"\n  publicly_accessible = false',
        )
    )
    outcome = propose_fix(provider, FILES, [TARGET], retriever)
    prompt = provider.requests[0].prompt
    assert "Winter-2024" not in prompt
    assert "__REDACTED_1__" in prompt
    assert "other/x.tf" not in prompt, "files from other modules are not sent"
    assert outcome.patch.errors == []
    assert 'password = "Winter-2024"\n  publicly_accessible = false' in outcome.patch.files["main.tf"]
    assert outcome.passages == [PASSAGE], "a source number that was never given is dropped"


def test_blocked_fix_is_retried_once_with_the_strong_model_and_the_reasons() -> None:
    bad, good = proposal("missing", "x"), proposal("publicly_accessible = true", "publicly_accessible = false")
    provider = Scripted(bad, good)
    outcome = propose_fix(provider, FILES, [TARGET], retriever)
    assert [r.tier for r in provider.requests] == ["default", "strong"]
    assert "was not found" in provider.requests[1].prompt
    assert (outcome.attempts, outcome.input_tokens, outcome.patch.errors) == (2, 14, [])
    assert propose_fix(Scripted(bad, bad), FILES, [TARGET], retriever).patch.errors


def test_declined_fix_is_not_retried() -> None:
    outcome = propose_fix(Scripted(proposal("", "", can_fix=False)), FILES, [TARGET], retriever)
    assert outcome.attempts == 1
    assert not outcome.proposal.can_fix


def test_detection_drops_unknown_controls_and_files() -> None:
    def item(**changes: Any) -> DetectedIssue:
        base = {
            "resource": "aws_db_instance.db",
            "path": "main.tf",
            "line": 3,
            "control_id": "rds.public_access",
            "reason": "r",
        }
        return DetectedIssue(**(base | changes))

    answers = [
        item(),
        item(),
        item(control_id="made.up"),
        item(path="/etc/passwd"),
        item(control_id="scan.suppression"),
    ]
    provider = Scripted(DetectionResult(findings=answers))
    findings, _ = detect(provider, FILES)
    assert [(f.rule_id, f.start_line, f.tool) for f in findings] == [("rds.public_access", 3, "ai")]
    assert "trivy" not in provider.requests[0].prompt.lower()


def test_cited_ignores_invented_numbers() -> None:
    assert cited([PASSAGE], [0, 1, 1, 2, -1]) == [PASSAGE]


def test_mock_provider_is_labelled_and_fixes_known_controls() -> None:
    mock = MockProvider()
    outcome = propose_fix(mock, FILES, [TARGET], retriever)
    assert outcome.proposal.summary.startswith("[Mock output, not AI]")
    assert outcome.patch.errors == []
    assert "publicly_accessible = false" in outcome.patch.files["main.tf"]
    assert "Winter-2024" in outcome.patch.files["main.tf"]
    result, _ = analyze(mock, FILES, TARGET, retriever)
    assert "[Mock output, not AI]" in result.value.explanation
    unknown = SimpleNamespace(**{**TARGET.__dict__, "control_id": "elb.https"})
    assert not propose_fix(mock, FILES, [unknown], lambda *_: []).proposal.can_fix


def test_mock_rules_use_known_controls() -> None:
    assert RULES.keys() <= get_catalogue().controls.keys()


def test_corpus_covers_every_control_and_uses_https() -> None:
    passages = load_corpus(default_corpus_dir())
    controls = get_catalogue().controls
    covered = {c for p in passages for c in p.controls}
    assert covered <= controls.keys() | set()
    assert controls.keys() - covered == set()
    assert all(p.source_url.startswith("https://") and len(p.content) > 100 for p in passages)

"""Amazon Bedrock through the Converse API, so any Bedrock text model can be used."""

import json
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import BaseModel

from app.ai.parsing import parse_json, provider_schema
from app.ai.provider import LLMRequest, LLMResult, ProviderError, Tier
from app.config import Settings

# EU inference profiles: prompts stay in EU regions. "global." profiles would not.
DEFAULT_MODELS: dict[Tier, str] = {
    "default": "eu.anthropic.claude-haiku-5-5",
    "strong": "eu.anthropic.claude-sonnet-5-5",
}
_RETRYABLE = {
    "ThrottlingException", "ModelTimeoutException", "ServiceUnavailableException", "InternalServerException",
    "ModelNotReadyException",
}  # fmt: skip
_HINTS = {
    "AccessDeniedException": "Bedrock denied access. Check the IAM policy and that model access is enabled.",
    "ThrottlingException": "Bedrock throttled the request. Check that the model's quota in this region is above 0.",
    "ResourceNotFoundException": "Bedrock did not find the model. Check LLM_MODEL and AWS_REGION.",
    "ValidationException": "Bedrock rejected the request as invalid.",
}


class BedrockProvider:
    name = "bedrock"
    is_mock = False

    def __init__(self, settings: Settings, client: Any = None) -> None:
        self._models = {
            "default": settings.llm_model or DEFAULT_MODELS["default"],
            "strong": settings.llm_strong_model or settings.llm_model or DEFAULT_MODELS["strong"],
        }
        self._max_tokens = settings.llm_max_output_tokens
        self._client = client or boto3.client(
            "bedrock-runtime",
            region_name=settings.aws_region,
            config=Config(
                retries={"max_attempts": 5, "mode": "adaptive"},
                read_timeout=settings.llm_timeout_seconds,
                connect_timeout=10,
            ),
        )

    def model_for(self, tier: Tier) -> str:
        return self._models[tier]

    def complete[T: BaseModel](self, request: LLMRequest, schema: type[T]) -> LLMResult[T]:
        model = self.model_for(request.tier)
        try:
            response = self._client.converse(
                modelId=model,
                system=[{"text": request.system}],
                messages=[{"role": "user", "content": [{"text": request.prompt}]}],
                # Always explicit: the default reserves the model maximum against the quota.
                inferenceConfig={"maxTokens": self._max_tokens},
                outputConfig={
                    "textFormat": {
                        "type": "json_schema",
                        "structure": {
                            "jsonSchema": {"name": schema.__name__, "schema": json.dumps(provider_schema(schema))}
                        },
                    }
                },
            )
        except ClientError as exc:
            code = exc.response["Error"]["Code"]
            raise ProviderError(_HINTS.get(code, f"Bedrock returned {code}."), retryable=code in _RETRYABLE) from exc
        except BotoCoreError as exc:
            raise ProviderError(f"Bedrock could not be reached: {type(exc).__name__}.", retryable=True) from exc

        stop = response["stopReason"]
        if stop == "max_tokens":
            raise ProviderError("The answer was cut off. Raise LLM_MAX_OUTPUT_TOKENS or scan fewer files.")
        if stop != "end_turn":
            raise ProviderError(f"The model did not complete the answer ({stop}).")
        # Reasoning blocks can come first, so select by type and not by position.
        text = "".join(block["text"] for block in response["output"]["message"]["content"] if "text" in block)
        usage = response["usage"]
        return LLMResult(parse_json(text, schema), model, usage["inputTokens"], usage["outputTokens"])

"""Claude through the Anthropic API."""

import anthropic
from pydantic import BaseModel, ValidationError

from app.ai.provider import LLMRequest, LLMResult, ProviderError, Tier
from app.config import Settings

DEFAULT_MODELS: dict[Tier, str] = {"default": "claude-haiku-5-5", "strong": "claude-sonnet-5-5"}


class AnthropicProvider:
    name = "anthropic"
    is_mock = False

    def __init__(self, settings: Settings, client: anthropic.Anthropic | None = None) -> None:
        self._models = {
            "default": settings.llm_model or DEFAULT_MODELS["default"],
            "strong": settings.llm_strong_model or settings.llm_model or DEFAULT_MODELS["strong"],
        }
        self._max_tokens = settings.llm_max_output_tokens
        key = settings.anthropic_api_key.get_secret_value() if settings.anthropic_api_key else None
        if client is None and not key:
            raise ProviderError("ANTHROPIC_API_KEY is not set.")
        self._client = client or anthropic.Anthropic(api_key=key, timeout=settings.llm_timeout_seconds)

    def model_for(self, tier: Tier) -> str:
        return self._models[tier]

    def complete[T: BaseModel](self, request: LLMRequest, schema: type[T]) -> LLMResult[T]:
        try:
            response = self._client.messages.parse(
                model=self.model_for(request.tier),
                max_tokens=self._max_tokens,
                system=request.system,
                messages=[{"role": "user", "content": request.prompt}],
                output_format=schema,
            )
        except anthropic.AuthenticationError as exc:
            raise ProviderError("The Anthropic API rejected the API key.") from exc
        except anthropic.RateLimitError as exc:
            raise ProviderError("The Anthropic API rate limit was reached.", retryable=True) from exc
        except anthropic.APIStatusError as exc:
            raise ProviderError(
                f"The Anthropic API returned status {exc.status_code}.", retryable=exc.status_code >= 500
            ) from exc
        except anthropic.APIConnectionError as exc:
            raise ProviderError("The Anthropic API could not be reached.", retryable=True) from exc
        except ValidationError as exc:
            # Truncated output fails validation inside the SDK before stop_reason can be read.
            raise ProviderError("The model returned an incomplete or invalid answer.", retryable=True) from exc

        # No silent fallback to another model: results must be attributable to the model recorded.
        if response.stop_reason == "refusal":
            raise ProviderError("The model declined to answer this request.")
        if response.stop_reason == "max_tokens" or response.parsed_output is None:
            raise ProviderError("The answer was cut off. Raise LLM_MAX_OUTPUT_TOKENS or scan fewer files.")
        return LLMResult(
            response.parsed_output, response.model, response.usage.input_tokens, response.usage.output_tokens
        )

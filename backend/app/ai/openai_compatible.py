"""Any server with an OpenAI-style chat completions endpoint, such as a local Ollama."""

import httpx
from pydantic import BaseModel

from app.ai.parsing import parse_json, provider_schema
from app.ai.provider import LLMRequest, LLMResult, ProviderError, Tier
from app.config import Settings


class OpenAICompatibleProvider:
    name = "openai_compatible"
    is_mock = False

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        if not settings.openai_base_url or not settings.llm_model:
            raise ProviderError("OPENAI_BASE_URL and LLM_MODEL must be set for this provider.")
        self._models = {"default": settings.llm_model, "strong": settings.llm_strong_model or settings.llm_model}
        self._max_tokens = settings.llm_max_output_tokens
        key = settings.openai_api_key.get_secret_value() if settings.openai_api_key else None
        self._client = client or httpx.Client(
            base_url=settings.openai_base_url.rstrip("/") + "/",
            headers={"Authorization": f"Bearer {key}"} if key else {},
            timeout=httpx.Timeout(settings.llm_timeout_seconds, connect=10),
        )

    def model_for(self, tier: Tier) -> str:
        return self._models[tier]

    def complete[T: BaseModel](self, request: LLMRequest, schema: type[T]) -> LLMResult[T]:
        model = self.model_for(request.tier)
        try:
            response = self._client.post(
                "chat/completions",
                json={
                    "model": model,
                    "max_tokens": self._max_tokens,
                    "messages": [
                        {"role": "system", "content": request.system},
                        {"role": "user", "content": request.prompt},
                    ],
                    "response_format": {
                        "type": "json_schema",
                        "json_schema": {"name": schema.__name__, "strict": True, "schema": provider_schema(schema)},
                    },
                },
            )
            response.raise_for_status()
            body = response.json()
            choice = body["choices"][0]
            finish, text, usage = choice.get("finish_reason"), choice["message"]["content"], body.get("usage") or {}
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            raise ProviderError(
                f"The LLM server returned status {status}.", retryable=status == 429 or status >= 500
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"The LLM server could not be reached: {type(exc).__name__}.", retryable=True) from exc
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderError("The LLM server sent an unexpected response.") from exc
        if finish == "length":
            raise ProviderError("The answer was cut off. Raise LLM_MAX_OUTPUT_TOKENS or scan fewer files.")
        return LLMResult(
            parse_json(text or "", schema), model, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)
        )

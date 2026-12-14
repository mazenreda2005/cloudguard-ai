"""Single entry point for LLM calls: provider selection, budget, leak check, usage log."""

import logging
from datetime import timedelta
from functools import lru_cache

from pydantic import BaseModel
from sqlalchemy import func, select

from app.ai.provider import LLMProvider, LLMRequest, LLMResult, ProviderError
from app.ai.redaction import assert_no_secrets
from app.config import Settings, get_settings
from app.db import session_scope
from app.models import LlmUsage, utcnow

logger = logging.getLogger(__name__)


def build_provider(settings: Settings) -> LLMProvider:
    """SDKs are imported only for the provider in use."""
    match settings.llm_provider:
        case "bedrock":
            from app.ai.bedrock import BedrockProvider

            return BedrockProvider(settings)
        case "anthropic":
            from app.ai.anthropic_provider import AnthropicProvider

            return AnthropicProvider(settings)
        case "openai_compatible":
            from app.ai.openai_compatible import OpenAICompatibleProvider

            return OpenAICompatibleProvider(settings)
        case _:
            from app.ai.mock import MockProvider

            return MockProvider()


@lru_cache
def get_provider() -> LLMProvider:
    return build_provider(get_settings())


def call[T: BaseModel](provider: LLMProvider, request: LLMRequest, schema: type[T]) -> LLMResult[T]:
    """Check the budget and the prompt, call the provider, and record token usage."""
    if not provider.is_mock:
        assert_no_secrets(f"{request.system}\n{request.prompt}")
        limit = get_settings().llm_daily_token_limit
        with session_scope() as session:
            since = utcnow() - timedelta(days=1)
            used = session.scalar(
                select(func.coalesce(func.sum(LlmUsage.input_tokens + LlmUsage.output_tokens), 0)).where(
                    LlmUsage.created_at >= since
                )
            )
        if used is not None and used >= limit:
            raise ProviderError(
                f"The daily limit of {limit:,} tokens is used up. Raise LLM_DAILY_TOKEN_LIMIT to continue."
            )
    result = provider.complete(request, schema)
    if not provider.is_mock:
        with session_scope() as session:
            session.add(
                LlmUsage(
                    provider=provider.name, model=result.model, purpose=request.purpose,
                    input_tokens=result.input_tokens, output_tokens=result.output_tokens,
                )
            )  # fmt: skip
    return result

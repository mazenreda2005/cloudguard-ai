"""Provider interface shared by every LLM backend."""

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from pydantic import BaseModel

Tier = Literal["default", "strong"]


class ProviderError(RuntimeError):
    """The provider could not return a valid answer. The message is safe to show."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


@dataclass(frozen=True)
class LLMRequest:
    purpose: Literal["analyze", "fix", "detect"]
    system: str
    prompt: str
    tier: Tier = "default"
    # Structured inputs for the mock provider. Real providers see only system and prompt.
    mock_context: dict[str, Any] = field(default_factory=dict, repr=False)


@dataclass(frozen=True)
class LLMResult[T: BaseModel]:
    value: T
    model: str
    input_tokens: int
    output_tokens: int


class LLMProvider(Protocol):
    name: str
    is_mock: bool

    def model_for(self, tier: Tier) -> str: ...

    def complete[T: BaseModel](self, request: LLMRequest, schema: type[T]) -> LLMResult[T]: ...

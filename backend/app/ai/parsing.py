"""Turn model text into validated objects."""

import re
from typing import Any

from pydantic import BaseModel, ValidationError

from app.ai.provider import ProviderError

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$")


def provider_schema(schema: type[BaseModel]) -> dict[str, Any]:
    return schema.model_json_schema()


def parse_json[T: BaseModel](text: str, schema: type[T]) -> T:
    """Validate strictly. Model output is untrusted, even with structured output enabled."""
    try:
        return schema.model_validate_json(_FENCE.sub("", text.strip()))
    except ValidationError as exc:
        fields = ", ".join(sorted({".".join(map(str, e["loc"])) or "document" for e in exc.errors()}))
        raise ProviderError(f"The model returned an invalid answer ({fields[:200]}).", retryable=True) from exc

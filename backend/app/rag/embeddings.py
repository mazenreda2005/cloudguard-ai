"""Local text embeddings. The model is baked into the image and runs on the CPU."""

from collections.abc import Sequence
from functools import lru_cache
from typing import Protocol

MODEL_NAME = "BAAI/bge-small-en-v1.5"


class Embedder(Protocol):
    def passages(self, texts: Sequence[str]) -> list[list[float]]: ...
    def query(self, text: str) -> list[float]: ...


class LocalEmbedder:
    def __init__(self) -> None:
        from fastembed import TextEmbedding

        self._model = TextEmbedding(MODEL_NAME, threads=2)

    def passages(self, texts: Sequence[str]) -> list[list[float]]:
        return [vector.tolist() for vector in self._model.passage_embed(texts)]

    def query(self, text: str) -> list[float]:
        return next(iter(self._model.query_embed(text))).tolist()  # type: ignore[no-any-return]


@lru_cache
def get_embedder() -> Embedder:
    return LocalEmbedder()

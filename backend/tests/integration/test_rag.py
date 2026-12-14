"""Retrieval with the real local embedding model and PostgreSQL."""

import pytest

from app.db import session_scope
from app.rag.embeddings import get_embedder
from app.rag.retrieve import ensure_index, retrieve


@pytest.mark.parametrize(
    ("query", "controls", "expected"),
    [
        ("S3 bucket versioning is not enabled", {"s3.versioning"}, "S3 versioning"),
        ("SSRF could steal the instance role credentials", set(), "Instance metadata service"),
        ("A deleted DynamoDB table cannot be restored to a point in time", set(), "DynamoDB recovery"),
        ("container runs as root", set(), "Pod security context"),
    ],
)
def test_retrieval_finds_the_right_guidance(db: None, query: str, controls: set[str], expected: str) -> None:
    embedder = get_embedder()
    with session_scope() as session:
        count = ensure_index(session, embedder)
        assert ensure_index(session, embedder) == count
    with session_scope() as session:
        passages = retrieve(session, embedder, query, controls)
    assert expected in [p.title for p in passages]
    if controls:
        assert passages[0].title == expected


def test_hostile_query_text_is_harmless(db: None) -> None:
    with session_scope() as session:
        ensure_index(session, get_embedder())
        assert len(retrieve(session, get_embedder(), "'; DROP TABLE users; -- \" ( | & !")) == 4

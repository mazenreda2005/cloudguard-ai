"""Index the corpus and retrieve passages with hybrid search."""

import logging
from collections.abc import Collection
from dataclasses import asdict, dataclass
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import KnowledgeChunk
from app.rag.corpus import corpus_hash, default_corpus_dir, load_corpus
from app.rag.embeddings import Embedder

logger = logging.getLogger(__name__)

_CANDIDATES = 12
_RRF_K = 60
# A passage written for the exact control outranks any text match.
_CONTROL_BOOST = 1.0


@dataclass(frozen=True)
class Passage:
    title: str
    source_url: str
    content: str
    score: float

    def citation(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if k != "content"}


def ensure_index(session: Session, embedder: Embedder) -> int:
    """Rebuild the index when the corpus has changed. Returns the number of passages."""
    passages = load_corpus(default_corpus_dir())
    current = corpus_hash(passages)
    indexed = session.scalar(select(func.count()).where(KnowledgeChunk.corpus_hash == current))
    if indexed == len(passages):
        return len(passages)
    vectors = embedder.passages([f"{p.title}\n{p.content}" for p in passages])
    session.execute(delete(KnowledgeChunk))
    session.add_all(
        KnowledgeChunk(
            corpus_hash=current, document=p.document, title=p.title, source_url=p.source_url,
            controls=list(p.controls), content=p.content, embedding=vector,
        )
        for p, vector in zip(passages, vectors, strict=True)
    )  # fmt: skip
    logger.info("Indexed %d passages", len(passages), extra={"event": "corpus_indexed"})
    return len(passages)


def retrieve(
    session: Session,
    embedder: Embedder,
    query: str,
    control_ids: Collection[str] = (),
    limit: int = 4,
) -> list[Passage]:
    """Combine full-text and vector rankings with reciprocal rank fusion."""
    terms = func.websearch_to_tsquery("english", " or ".join(query.split()))
    by_text = session.scalars(
        select(KnowledgeChunk)
        .where(KnowledgeChunk.tsv.bool_op("@@")(terms))
        .order_by(func.ts_rank_cd(KnowledgeChunk.tsv, terms).desc(), KnowledgeChunk.id)
        .limit(_CANDIDATES)
    ).all()
    by_vector = session.scalars(
        select(KnowledgeChunk)
        .order_by(KnowledgeChunk.embedding.cosine_distance(embedder.query(query)), KnowledgeChunk.id)
        .limit(_CANDIDATES)
    ).all()
    by_control = (
        session.scalars(select(KnowledgeChunk).where(KnowledgeChunk.controls.overlap(sorted(control_ids)))).all()
        if control_ids
        else []
    )

    scores: dict[int, float] = {}
    chunks: dict[int, KnowledgeChunk] = {}
    for ranking in (by_text, by_vector):
        for rank, chunk in enumerate(ranking, 1):
            chunks[chunk.id] = chunk
            scores[chunk.id] = scores.get(chunk.id, 0.0) + 1 / (_RRF_K + rank)
    for chunk in by_control:
        chunks[chunk.id] = chunk
        scores[chunk.id] = scores.get(chunk.id, 0.0) + _CONTROL_BOOST
    best = sorted(scores, key=lambda i: (-scores[i], i))[:limit]
    return [Passage(chunks[i].title, chunks[i].source_url, chunks[i].content, round(scores[i], 4)) for i in best]

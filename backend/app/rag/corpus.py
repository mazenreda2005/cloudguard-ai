"""Load the curated security guidance used for retrieval.

Each "## " section of knowledge/*.md is one passage, headed by the official
source it summarizes and the controls it covers.
"""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

_FIELD = re.compile(r"^(source|controls):\s*(.+)$", re.M)


@dataclass(frozen=True)
class CorpusPassage:
    document: str
    title: str
    source_url: str
    controls: tuple[str, ...]
    content: str


def default_corpus_dir() -> Path:
    """knowledge/ sits next to app/ in the image and one level higher in the repository."""
    root = Path(__file__).resolve().parents[2]
    return root / "knowledge" if (root / "knowledge").is_dir() else root.parent / "knowledge"


def load_corpus(directory: Path) -> list[CorpusPassage]:
    passages: list[CorpusPassage] = []
    for path in sorted(directory.glob("*.md")):
        for section in re.split(r"^## ", path.read_text(encoding="utf-8"), flags=re.M)[1:]:
            title, _, body = section.partition("\n")
            fields = dict(_FIELD.findall(body))
            if not fields.keys() >= {"source", "controls"}:
                raise ValueError(f"{path.name}: section {title!r} needs source and controls lines")
            passages.append(
                CorpusPassage(
                    document=path.stem,
                    title=title.strip(),
                    source_url=fields["source"].strip(),
                    controls=tuple(c.strip() for c in fields["controls"].split(",")),
                    content=_FIELD.sub("", body).strip(),
                )
            )
    return passages


def corpus_hash(passages: list[CorpusPassage]) -> str:
    return hashlib.sha256(repr(passages).encode()).hexdigest()

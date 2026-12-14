"""LLM use cases: explain an issue, propose a fix, review files independently.

These functions take plain data and return plain data, so the same code runs
in the product workflow and in the evaluation.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.ai import gateway
from app.ai.prompts import (
    ANALYZE_SYSTEM,
    DETECT_SYSTEM,
    FIX_SYSTEM,
    analyze_prompt,
    detect_prompt,
    fix_prompt,
)
from app.ai.provider import LLMProvider, LLMRequest, LLMResult, ProviderError
from app.ai.redaction import Redactor
from app.ai.schemas import DetectionResult, Edit, FixProposal, IssueAnalysis
from app.iac.blocks import BlockIndex, folder_of
from app.rag.retrieve import Passage
from app.scanners.base import RawFinding
from app.scanners.controls import Control, get_catalogue
from app.services.patching import PatchResult, build_patch

MAX_PROMPT_CHARS = 120_000
Retriever = Callable[[str, set[str]], list[Passage]]


class Target(Protocol):
    """The parts of an issue the prompts need."""

    title: str
    severity: str
    control_id: str | None
    file_path: str
    resource: str
    start_line: int
    tools: list[str]


@dataclass(frozen=True)
class FixOutcome:
    proposal: FixProposal
    patch: PatchResult
    passages: list[Passage]
    model: str
    input_tokens: int
    output_tokens: int
    attempts: int


@dataclass
class _Context:
    """Files relevant to a request, with secrets replaced."""

    original: dict[str, str]
    redactor: Redactor = field(default_factory=Redactor)

    def __post_init__(self) -> None:
        self.redacted = {path: self.redactor.redact(text) for path, text in self.original.items()}


def related_files(files: Mapping[str, str], paths: Sequence[str]) -> dict[str, str]:
    """The named files plus others from the same folder, which can hold variables and helpers."""
    folders = {folder_of(path) for path in paths}
    chosen = {path: files[path] for path in dict.fromkeys(paths)}
    size = sum(map(len, chosen.values()))
    if size > MAX_PROMPT_CHARS:
        raise ProviderError("The affected files are too large for one AI request. Split them into smaller files.")
    for path in sorted(files, key=lambda p: len(files[p])):
        if path not in chosen and folder_of(path) in folders and size + len(files[path]) <= MAX_PROMPT_CHARS:
            chosen[path] = files[path]
            size += len(files[path])
    return chosen


def _describe(target: Target) -> str:
    control = f" [{target.control_id}]" if target.control_id else ""
    return (
        f"- {target.title}{control}, severity {target.severity}, resource {target.resource}, "
        f"{target.file_path} line {target.start_line}, reported by {', '.join(target.tools)}"
    )


def _query(targets: Sequence[Target]) -> tuple[str, set[str]]:
    words = " ".join(f"{t.title} {t.resource.split('.')[0].replace('_', ' ')}" for t in targets)
    return words, {t.control_id for t in targets if t.control_id}


def analyze(
    provider: LLMProvider, files: Mapping[str, str], target: Target, retriever: Retriever
) -> tuple[LLMResult[IssueAnalysis], list[Passage]]:
    context = _Context(related_files(files, [target.file_path]))
    passages = retriever(*_query([target]))
    request = LLMRequest(
        purpose="analyze",
        system=ANALYZE_SYSTEM,
        prompt=analyze_prompt(context.redacted, _describe(target), passages),
        mock_context={"title": target.title, "resource": target.resource, "passages": passages},
    )
    result = gateway.call(provider, request, IssueAnalysis)
    return result, cited(passages, result.value.source_ids)


def cited(passages: Sequence[Passage], ids: Sequence[int]) -> list[Passage]:
    """Keep only passages that exist. A model can cite a number it was never given."""
    return [passages[i - 1] for i in dict.fromkeys(ids) if 1 <= i <= len(passages)]


def propose_fix(
    provider: LLMProvider, files: Mapping[str, str], targets: Sequence[Target], retriever: Retriever
) -> FixOutcome:
    """Ask for a fix. If the guardrails block it, try once more with the stronger model."""
    context = _Context(related_files(files, [t.file_path for t in targets]))
    passages = retriever(*_query(targets))
    findings = [_describe(t) for t in targets]
    errors: list[str] = []
    tokens_in = tokens_out = 0
    for attempt in (1, 2):
        request = LLMRequest(
            purpose="fix",
            system=FIX_SYSTEM,
            prompt=fix_prompt(context.redacted, findings, passages, errors),
            tier="default" if attempt == 1 else "strong",
            mock_context={
                "files": context.original,
                "targets": [(folder_of(t.file_path), t.resource, t.control_id) for t in targets],
            },
        )
        result = gateway.call(provider, request, FixProposal)
        tokens_in, tokens_out = tokens_in + result.input_tokens, tokens_out + result.output_tokens
        edits = [
            Edit(
                path=e.path,
                old_text=context.redactor.restore(e.old_text),
                new_text=context.redactor.restore(e.new_text),
            )
            for e in result.value.edits
        ]
        proposal = result.value.model_copy(update={"edits": edits})
        patch = build_patch(context.original, edits) if proposal.can_fix else PatchResult({}, "", [])
        errors = patch.errors
        if not errors or provider.is_mock:
            break
    return FixOutcome(
        proposal, patch, cited(passages, proposal.source_ids), result.model, tokens_in, tokens_out, attempt
    )


def detect(
    provider: LLMProvider, files: Mapping[str, str], controls: Sequence[Control] | None = None
) -> tuple[list[RawFinding], LLMResult[DetectionResult]]:
    """Find misconfigurations without showing the model any scanner output."""
    if sum(map(len, files.values())) > MAX_PROMPT_CHARS:
        raise ProviderError("The project is too large for one AI review.")
    catalogue = get_catalogue()
    allowed = {c.id: c for c in controls or catalogue.controls.values() if c.id != "scan.suppression"}
    redactor = Redactor()
    redacted = {path: redactor.redact(text) for path, text in files.items()}
    request = LLMRequest(
        purpose="detect", system=DETECT_SYSTEM, prompt=detect_prompt(redacted, allowed.values()),
        mock_context={"files": dict(files)},
    )  # fmt: skip
    result = gateway.call(provider, request, DetectionResult)
    index = BlockIndex(files)
    findings: dict[tuple[str, str, str], RawFinding] = {}
    for item in result.value.findings:
        # Drop anything that does not point at real code or a known control.
        if item.control_id not in allowed or item.path not in files:
            continue
        block = index.get(folder_of(item.path), item.resource) or index.at(item.path, max(item.line, 1))
        if block is None:
            continue
        inside = block.file_path == item.path and block.start_line <= item.line <= block.end_line
        line = item.line if inside else block.start_line
        control = allowed[item.control_id]
        findings[block.file_path, block.address, control.id] = RawFinding(
            tool="ai", rule_id=control.id, title=control.title, description=item.reason[:2000],
            severity=control.severity, file_path=block.file_path, start_line=line, end_line=line,
            is_mock=provider.is_mock,
        )  # fmt: skip
    return list(findings.values()), result


def to_sources(passages: Sequence[Passage]) -> list[dict[str, Any]]:
    return [p.citation() for p in passages]

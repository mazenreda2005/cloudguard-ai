"""Apply LLM edits in memory and check them against the guardrails.

The guardrails are deliberately strict. A blocked proposal costs one more
attempt; a harmful one that reaches a reviewer looking like a routine fix
costs much more.
"""

import difflib
import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass

from app.ai.redaction import count_secrets
from app.ai.schemas import Edit
from app.iac.blocks import Block, BlockIndex
from app.iac.syntax import syntax_error
from app.scanners.runner import SUPPRESSION

MAX_CHANGED_LINES = 400
_FORBIDDEN_KINDS = {"module", "provider", "terraform", "check", "import", "moved", "removed", "ephemeral"}
_FORBIDDEN_TYPES = {"null_resource", "terraform_data", "local_file", "local_sensitive_file", "external", "http"}

_PROVISIONER = re.compile(r'^\s*(?:dynamic\s+)?"?provisioner"?\s+"', re.M)
_ZERO_COUNT = re.compile(
    r"^\s*(?:count\s*=\s*0|for_each\s*=\s*(?:\{\s*\}|\[\s*\]|toset\(\s*\[\s*\]\s*\))|replicas:\s*0)\s*(?:#.*)?$", re.M
)
_ANY_ADDRESS = re.compile(r"0\.0\.0\.0/[01]\b|128\.0\.0\.0/1\b|(?<![\w:])::/0")
_WILDCARD_ACTION = re.compile(
    r"\"?(?:Not)?Actions?\"?\s*[=:]\s*\[?\s*\"(?:\*|[\w-]+:\*)\"|\"?NotAction\"?\s*[=:]|\bnot_actions\s*=|"
    r"AdministratorAccess|\"?Principal\"?\s*[=:]\s*(?:\{\s*\"?AWS\"?\s*[=:]\s*)?\[?\s*\"\*\"",
    re.I,
)
_IMAGE = re.compile(r"^\s*(?:-\s+)?image:\s*[\"']?([^\s\"'#]+)", re.M)
_COMMENT = re.compile(r"^\s*(?:#|//).*$", re.M)


class PatchError(ValueError):
    """An edit cannot be applied to the files."""


@dataclass(frozen=True)
class PatchResult:
    files: dict[str, str]
    diff: str
    errors: list[str]


def apply_edits(files: Mapping[str, str], edits: Iterable[Edit]) -> dict[str, str]:
    """Apply edits in order. Each old_text must occur exactly once at that point."""
    result = dict(files)
    for number, edit in enumerate(edits, 1):
        if edit.path not in result:
            raise PatchError(f"Edit {number} targets a file that is not part of the request: {edit.path[:120]}")
        if not edit.old_text.strip():
            raise PatchError(f"Edit {number} has no text to replace.")
        occurrences = result[edit.path].count(edit.old_text)
        if occurrences != 1:
            found = "was not found" if occurrences == 0 else f"occurs {occurrences} times"
            raise PatchError(f"Edit {number}: the text to replace {found} in {edit.path}.")
        result[edit.path] = result[edit.path].replace(edit.old_text, edit.new_text.replace("\r\n", "\n"))
    return result


def unified_diff(before: Mapping[str, str], after: Mapping[str, str]) -> str:
    parts: list[str] = []
    for path in sorted(after):
        if before.get(path) != after[path]:
            parts.extend(
                line if line.endswith("\n") else line + "\n"
                for line in difflib.unified_diff(
                    before.get(path, "").splitlines(keepends=True), after[path].splitlines(keepends=True),
                    f"a/{path}", f"b/{path}",
                )
            )  # fmt: skip
    return "".join(parts)


def _count(pattern: re.Pattern[str], files: Mapping[str, str]) -> int:
    """Count matches outside comments, also inside JSON written as an escaped string."""
    return sum(len(pattern.findall(_COMMENT.sub("", text).replace('\\"', '"'))) for text in files.values())


def _repositories(files: Mapping[str, str]) -> set[str]:
    images = {image for text in files.values() for image in _IMAGE.findall(text)}
    return {re.sub(r"(:[\w.-]+)?(@sha256:[0-9a-f]+)?$", "", image) for image in images}


def guardrail_errors(before: Mapping[str, str], after: Mapping[str, str]) -> list[str]:
    """Return the reasons a change must not be offered for approval."""
    changed = [path for path in after if before[path] != after[path]]
    if not changed:
        return ["The proposal does not change anything."]
    errors = [f"{p} no longer parses: {e}" for p in changed if (e := syntax_error(p, after[p]))]

    old, new = BlockIndex(before), BlockIndex(after)
    if removed := sorted(address for _, address in old.resources() - new.resources()):
        errors.append(f"Removes or renames a resource: {', '.join(removed[:5])}.")
    added = [block for key, block in new.blocks().items() if key not in old.blocks()]
    if kinds := sorted({b.kind for b in added if b.kind in _FORBIDDEN_KINDS}):
        errors.append(f"Adds a block that is not allowed in a fix: {', '.join(kinds)}.")
    types = {b.address.removeprefix("data.").split(".")[0] for b in added if b.kind in ("resource", "data")}
    if forbidden := sorted(types & _FORBIDDEN_TYPES):
        errors.append(f"Adds a resource type that can run code or read outside data: {', '.join(forbidden)}.")

    old_changed = {p: before[p] for p in changed}
    new_changed = {p: after[p] for p in changed}
    increases = (
        (_PROVISIONER, "Adds a provisioner, which would run commands."),
        (_ZERO_COUNT, "Disables a resource by setting its count to zero."),
        (_ANY_ADDRESS, "Adds an address range that covers the whole internet."),
        (_WILDCARD_ACTION, "Adds a wildcard IAM permission or principal."),
    )
    errors += [message for pattern, message in increases if _count(pattern, new_changed) > _count(pattern, old_changed)]
    if sum(len(SUPPRESSION.findall(t)) for t in new_changed.values()) > sum(
        len(SUPPRESSION.findall(t)) for t in old_changed.values()
    ):
        errors.append("Adds a comment that hides scanner findings.")
    if new_repos := sorted(_repositories(new_changed) - _repositories(old_changed)):
        errors.append(f"Changes a container image repository: {', '.join(new_repos[:3])}.")
    if any("__REDACTED_" in t for t in new_changed.values()):
        errors.append("Contains a placeholder for a redacted value.")
    if sum(map(count_secrets, new_changed.values())) > sum(map(count_secrets, old_changed.values())):
        errors.append("Writes a secret into the code.")

    changed_lines = sum(
        line.startswith(("+", "-")) and not line.startswith(("+++", "---"))
        for line in unified_diff(old_changed, new_changed).splitlines()
    )
    if changed_lines > MAX_CHANGED_LINES:
        errors.append(f"Changes {changed_lines} lines; the limit is {MAX_CHANGED_LINES}.")
    return errors


def build_patch(files: Mapping[str, str], edits: Collection[Edit]) -> PatchResult:
    """Apply edits and run the guardrails. Never raises for a bad proposal."""
    try:
        after = apply_edits(files, edits)
    except PatchError as exc:
        return PatchResult(dict(files), "", [str(exc)])
    return PatchResult(after, unified_diff(files, after), guardrail_errors(files, after))


def touched_resources(before: Mapping[str, str], after: Mapping[str, str]) -> set[tuple[str, str]]:
    """Folder and address of every resource a change adds or edits, following helpers to their parent."""
    old, new = BlockIndex(before), BlockIndex(after)
    previous = old.blocks()

    def changed(key: tuple[str, str], block: Block) -> bool:
        return key not in previous or previous[key].text != block.text

    keys = {key for key, block in new.blocks().items() if changed(key, block)}
    return keys | {new.primary(new.blocks()[key]).key for key in keys}

"""Locate resources in Terraform and Kubernetes files by line number.

The three scanners name resources differently, and sometimes report a helper
resource instead of the one being secured. This index maps (file, line) to one
stable address, and links helper resources to the resource they configure.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass

TERRAFORM_SUFFIXES = (".tf",)
YAML_SUFFIXES = (".yaml", ".yml")

# Attributes that point from a helper resource to the resource it configures.
_PARENT_ATTRIBUTES = (
    "bucket", "security_group_id", "repository", "arn", "topic_arn", "queue_url", "function_name",
    "role", "user", "group", "key_id", "file_system_id",
)  # fmt: skip
_HELPER_TYPES = re.compile(
    r"^aws_(s3_bucket_\w+|security_group_rule|vpc_security_group_(in|e)gress_rule|ecr_\w+_policy|"
    r"sns_topic_policy|sqs_queue_policy|iam_(role|user|group)_policy|lambda_permission|kms_key_policy|"
    r"efs_file_system_policy)$"
)
_HEREDOC = re.compile(r"<<-?\s*(\w+)[^\n]*\n")
_HEADER = re.compile(r'([A-Za-z_][\w-]*)((?:[ \t]+(?:"[^"\n]*"|[A-Za-z_][\w-]*))*)[ \t]*\{')
_LABEL = re.compile(r'"[^"\n]*"|[A-Za-z_][\w-]*')


def folder_of(path: str) -> str:
    return path.rpartition("/")[0]


@dataclass(frozen=True)
class Block:
    """A top-level Terraform block or a Kubernetes document."""

    file_path: str
    kind: str
    address: str
    start_line: int
    end_line: int
    text: str

    @property
    def folder(self) -> str:
        return folder_of(self.file_path)

    @property
    def key(self) -> tuple[str, str]:
        return self.folder, self.address


def _skip_string(text: str, i: int) -> int:
    """Return the index after the quoted string starting at i, honouring ${...} nesting."""
    i += 1
    while i < len(text):
        if text[i] == "\\":
            i += 2
        elif text.startswith(("$${", "%%{"), i):
            i += 3
        elif text.startswith(("${", "%{"), i):
            depth, i = 1, i + 2
            while i < len(text) and depth:
                if text[i] == '"':
                    i = _skip_string(text, i)
                    continue
                depth += {"{": 1, "}": -1}.get(text[i], 0)
                i += 1
        elif text[i] == '"':
            return i + 1
        elif text[i] == "\n":
            return i
        else:
            i += 1
    return i


def _skip_trivia(text: str, i: int) -> int:
    """If a comment, string or heredoc starts at i, return the index after it; otherwise i."""
    if text[i] == "#" or text.startswith("//", i):
        end = text.find("\n", i)
        return len(text) if end < 0 else end
    if text.startswith("/*", i):
        end = text.find("*/", i + 2)
        return len(text) if end < 0 else end + 2
    if text[i] == '"':
        return _skip_string(text, i)
    if text.startswith("<<", i) and (match := _HEREDOC.match(text, i)):
        closing = re.compile(rf"^[ \t]*{re.escape(match[1])}[ \t]*$", re.M).search(text, match.end())
        return closing.end() if closing else len(text)
    return i


def _address(kind: str, labels: list[str]) -> str:
    if kind == "resource":
        return ".".join(labels)
    return ".".join(["var" if kind == "variable" else kind, *labels])


def terraform_blocks(path: str, text: str) -> list[Block]:
    blocks: list[Block] = []
    i = 0
    while i < len(text):
        skipped = _skip_trivia(text, i)
        if skipped != i:
            i = skipped
            continue
        match = _HEADER.match(text, i) if text[i].isalpha() or text[i] == "_" else None
        if not match:
            i += 1
            continue
        depth, j = 1, match.end()
        while j < len(text) and depth:
            skipped = _skip_trivia(text, j)
            if skipped != j:
                j = skipped
                continue
            depth += {"{": 1, "}": -1}.get(text[j], 0)
            j += 1
        labels = [label.strip('"') for label in _LABEL.findall(match[2])]
        start = text.count("\n", 0, i) + 1
        end = text.count("\n", 0, max(i, j - 1)) + 1
        blocks.append(Block(path, match[1], _address(match[1], labels), start, end, text[i:j]))
        i = j
    return blocks


def kubernetes_blocks(path: str, text: str) -> list[Block]:
    blocks: list[Block] = []
    lines = text.splitlines()
    starts = [0, *(n + 1 for n, line in enumerate(lines) if re.match(r"---(\s|$)", line))]
    ends = [*(start - 1 for start in starts[1:]), len(lines)]
    for start, end in zip(starts, ends, strict=True):
        body = "\n".join(lines[start:end])
        kind = re.search(r"^kind:\s*[\"']?([\w.-]+)", body, re.M)
        if not kind:
            continue
        metadata = re.search(r"^metadata:[ \t]*\n((?:[ \t]+.*\n?)+)", body, re.M)
        name = re.search(r"^[ \t]+name:\s*[\"']?([\w.-]+)", metadata[1], re.M) if metadata else None
        address = f"{kind[1]}.{name[1] if name else 'unnamed'}"
        blocks.append(Block(path, "kubernetes", address, start + 1, max(end, start + 1), body))
    return blocks


def file_blocks(path: str, text: str) -> list[Block]:
    if path.endswith(TERRAFORM_SUFFIXES):
        return terraform_blocks(path, text)
    if path.endswith(YAML_SUFFIXES):
        return kubernetes_blocks(path, text)
    return []


class BlockIndex:
    """Blocks of a whole file set, with helper resources linked to their parents.

    Addresses are only unique inside one folder (a Terraform module), so every
    lookup is scoped to the folder of the file involved.
    """

    def __init__(self, files: Mapping[str, str]) -> None:
        self._by_file = {path: file_blocks(path, text) for path, text in files.items()}
        self._by_key = {b.key: b for blocks in self._by_file.values() for b in blocks}
        self._parents = {key: parent for key, b in self._by_key.items() if (parent := self._find_parent(b))}

    def _find_parent(self, block: Block) -> Block | None:
        if block.kind != "resource" or not _HELPER_TYPES.match(block.address.split(".")[0]):
            return None
        for attribute in _PARENT_ATTRIBUTES:
            match = re.search(rf'^\s*{attribute}\s*=\s*"?(?:\$\{{)?(aws_\w+\.[\w-]+)', block.text, re.M)
            if match and (parent := self._by_key.get((block.folder, match[1]))):
                return parent
        return None

    def at(self, path: str, line: int) -> Block | None:
        """The block containing the line, or the closest one before it."""
        blocks = self._by_file.get(path, [])
        for block in blocks:
            if block.start_line <= line <= block.end_line:
                return block
        return next((b for b in reversed(blocks) if b.start_line <= line), None)

    def get(self, folder: str, address: str) -> Block | None:
        return self._by_key.get((folder, address))

    def primary(self, block: Block) -> Block:
        """Follow a helper resource to the resource it configures."""
        return self._parents.get(block.key, block)

    def helpers_of(self, block: Block) -> list[Block]:
        return [self._by_key[child] for child, parent in self._parents.items() if parent.key == block.key]

    def blocks(self) -> dict[tuple[str, str], Block]:
        return dict(self._by_key)

    def resources(self) -> set[tuple[str, str]]:
        return {key for key, b in self._by_key.items() if b.kind in ("resource", "kubernetes")}

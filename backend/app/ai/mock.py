"""Deterministic provider for local development and tests.

It applies fixed text rules to a handful of controls. It is not an AI model,
its output says so, and evaluation results produced with it are never
presented as results of the AI-assisted workflow.
"""

import difflib
import re
from collections.abc import Callable

from pydantic import BaseModel

from app.ai.provider import LLMRequest, LLMResult, Tier
from app.ai.schemas import DetectedIssue, DetectionResult, Edit, FixProposal, IssueAnalysis
from app.iac.blocks import Block, BlockIndex

Rule = Callable[[Block, list[Block]], list[Edit]]


def _set(attribute: str, value: str) -> Rule:
    """Set a top-level attribute, replacing it if present and adding it if not."""

    def rule(block: Block, _: list[Block]) -> list[Edit]:
        pattern = re.compile(rf"^(\s*{attribute}\s*=\s*).*$", re.M)
        if pattern.search(block.text):
            new = pattern.sub(lambda m: m[1] + value, block.text, count=1)
        else:
            new = re.sub(r"\n\}$", f"\n  {attribute} = {value}\n}}", block.text)
        return [Edit(path=block.file_path, old_text=block.text, new_text=new)]

    return rule


def _add_block(name: str, body: str) -> Rule:
    def rule(block: Block, _: list[Block]) -> list[Edit]:
        if re.search(rf"^\s*{name}\s*\{{", block.text, re.M):
            return []
        new = re.sub(r"\n\}$", f"\n\n  {name} {{\n    {body}\n  }}\n}}", block.text)
        return [Edit(path=block.file_path, old_text=block.text, new_text=new)]

    return rule


def _helper(kind: str, body: str) -> Rule:
    """Add a helper resource after a bucket, or rewrite the existing one."""

    def rule(block: Block, helpers: list[Block]) -> list[Edit]:
        name = block.address.split(".")[1]
        existing = next((h for h in helpers if h.address.startswith(f"{kind}.")), None)
        label = existing.address.split(".")[1] if existing else name
        text = f'resource "{kind}" "{label}" {{\n  bucket = {block.address}.id\n{body}\n}}'
        target = existing or block
        new = text if existing else f"{block.text}\n\n{text}"
        return [Edit(path=target.file_path, old_text=target.text, new_text=new)]

    return rule


def _private_acl(_: Block, helpers: list[Block]) -> list[Edit]:
    return [
        Edit(path=h.file_path, old_text=h.text, new_text=re.sub(r'(acl\s*=\s*)"[^"]*"', r'\1"private"', h.text))
        for h in helpers
        if h.address.startswith("aws_s3_bucket_acl.")
    ]


def _close_ingress(block: Block, _: list[Block]) -> list[Edit]:
    def close(match: re.Match[str]) -> str:
        return re.sub(r'"(?:0\.0\.0\.0/0)"', '"10.0.0.0/8"', match[0])

    new = re.sub(r"ingress\s*\{.*?\n  \}", close, block.text, flags=re.S)
    return [] if new == block.text else [Edit(path=block.file_path, old_text=block.text, new_text=new)]


RULES: dict[str, Rule] = {
    "s3.public_access_block": _helper(
        "aws_s3_bucket_public_access_block",
        "  block_public_acls       = true\n  block_public_policy     = true\n"
        "  ignore_public_acls      = true\n  restrict_public_buckets = true",
    ),
    "s3.versioning": _helper("aws_s3_bucket_versioning", '  versioning_configuration {\n    status = "Enabled"\n  }'),
    "s3.public_acl": _private_acl,
    "network.open_ingress": _close_ingress,
    "rds.public_access": _set("publicly_accessible", "false"),
    "rds.encryption": _set("storage_encrypted", "true"),
    "rds.backup": _set("backup_retention_period", "7"),
    "rds.deletion_protection": _set("deletion_protection", "true"),
    "ebs.encryption": _set("encrypted", "true"),
    "efs.encryption": _set("encrypted", "true"),
    "ec2.imdsv2": _add_block("metadata_options", 'http_tokens = "required"'),
    "kms.rotation": _set("enable_key_rotation", "true"),
    "cloudtrail.multi_region": _set("is_multi_region_trail", "true"),
    "cloudtrail.log_validation": _set("enable_log_file_validation", "true"),
    "sns.encryption": _set("kms_master_key_id", '"alias/aws/sns"'),
    "dynamodb.pitr": _add_block("point_in_time_recovery", "enabled = true"),
    "ecr.scan_on_push": _add_block("image_scanning_configuration", "scan_on_push = true"),
    "ecr.immutable_tags": _set("image_tag_mutability", '"IMMUTABLE"'),
    "cloudwatch.retention": _set("retention_in_days", "365"),
}


def _small_edits(path: str, old: str, new: str) -> list[Edit]:
    """Describe a change as edits with just enough context, so two fixes to one file can coexist."""
    before, after = old.splitlines(keepends=True), new.splitlines(keepends=True)
    edits = []
    for tag, i, j, k, m in difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        head = tail = 0
        while not (text := "".join(before[i - head : j + tail])).strip() or old.count(text) > 1:
            if i - head > 0:
                head += 1
            elif j + tail < len(before):
                tail += 1
            else:
                break
        context = "".join(before[i - head : i]), "".join(before[j : j + tail])
        edits.append(Edit(path=path, old_text=text, new_text=context[0] + "".join(after[k:m]) + context[1]))
    return edits


class MockProvider:
    name = "mock"
    is_mock = True

    def model_for(self, tier: Tier) -> str:
        return "mock-rules-v1"

    def complete[T: BaseModel](self, request: LLMRequest, schema: type[T]) -> LLMResult[T]:
        builders: dict[type[BaseModel], Callable[[LLMRequest], BaseModel]] = {
            IssueAnalysis: self._analyze,
            FixProposal: self._fix,
            DetectionResult: self._detect,
        }
        value = builders[schema](request)
        return LLMResult(schema.model_validate(value.model_dump()), self.model_for(request.tier), 0, 0)

    @staticmethod
    def _analyze(request: LLMRequest) -> IssueAnalysis:
        title, resource = request.mock_context["title"], request.mock_context["resource"]
        return IssueAnalysis(
            explanation=f"[Mock output, not AI] {title} on {resource}. Configure a real LLM for an explanation.",
            attack_scenario="Not assessed in mock mode.",
            impact="Not assessed in mock mode.",
            recommendation="Read the linked scanner guidance for this rule.",
            exploitability="medium",
            assessment="needs_context",
            assessment_reason="Mock mode does not assess findings.",
            source_ids=[1] if request.mock_context.get("passages") else [],
        )

    @staticmethod
    def _fix(request: LLMRequest) -> FixProposal:
        files: dict[str, str] = dict(request.mock_context["files"])
        edits: list[Edit] = []
        unsupported: list[str] = []
        for folder, address, control_id in request.mock_context["targets"]:
            index = BlockIndex(files)
            block, rule = index.get(folder, address), RULES.get(control_id or "")
            new = rule(block, index.helpers_of(block)) if block and rule else []
            if not new:
                unsupported.append(control_id or "unmapped rule")
            for edit in new:
                # Later rules must see earlier changes, so merge edits to the same text.
                files[edit.path] = files[edit.path].replace(edit.old_text, edit.new_text, 1)
        if unsupported:
            return FixProposal(
                can_fix=False, summary="No mock rule for this finding.", edits=[], source_ids=[], side_effects="None.",
                rationale=f"Mock mode has no rule for: {', '.join(sorted(set(unsupported)))}.",
            )  # fmt: skip
        for path, text in files.items():
            if text != request.mock_context["files"][path]:
                edits.extend(_small_edits(path, request.mock_context["files"][path], text))
        return FixProposal(
            can_fix=True, summary="[Mock output, not AI] Applied fixed rules for the selected findings.", edits=edits,
            rationale="Generated by the deterministic mock provider.", side_effects="Not assessed in mock mode.",
            source_ids=[],
        )  # fmt: skip

    @staticmethod
    def _detect(request: LLMRequest) -> DetectionResult:
        """One trivial rule, enough to exercise the pipeline."""
        findings = [
            DetectedIssue(
                resource=block.address, path=block.file_path, line=block.start_line, control_id="network.open_ingress",
                reason="[Mock output, not AI] The block contains 0.0.0.0/0.",
            )
            for block in BlockIndex(request.mock_context["files"]).blocks().values()
            if block.address.startswith("aws_security_group.") and "0.0.0.0/0" in block.text
        ]  # fmt: skip
        return DetectionResult(findings=findings)

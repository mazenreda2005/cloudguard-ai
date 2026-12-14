"""Structured outputs the LLM must return.

Every field is required and no length limits appear in the schema, because
provider-side structured output supports only a subset of JSON Schema. Limits
are enforced in code instead.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IssueAnalysis(_Strict):
    explanation: str = Field(description="What is misconfigured, in plain language, citing the attribute involved.")
    attack_scenario: str = Field(description="A realistic way this could be abused, or why it is hard to abuse.")
    impact: str = Field(description="What the owner could lose.")
    recommendation: str = Field(description="What to change, without code.")
    exploitability: Literal["low", "medium", "high"]
    assessment: Literal["confirmed", "likely_false_positive", "needs_context"]
    assessment_reason: str = Field(description="Why the finding is or is not a real problem in this code.")
    source_ids: list[int] = Field(description="Numbers of the reference passages that support the answer.")


class Edit(_Strict):
    path: str = Field(description="File to change, exactly as given.")
    old_text: str = Field(description="Text copied exactly from the file. It must occur exactly once in it.")
    new_text: str = Field(description="Replacement text.")


class FixProposal(_Strict):
    can_fix: bool = Field(description="False if a safe fix needs information that is not in the code.")
    summary: str = Field(description="One sentence describing the change.")
    rationale: str = Field(description="Why this change resolves the issue.")
    side_effects: str = Field(description="What may break or need action before deploying, or 'None expected'.")
    edits: list[Edit]
    source_ids: list[int]


class DetectedIssue(_Strict):
    resource: str = Field(description="Address such as aws_s3_bucket.logs or Deployment.api.")
    path: str
    line: int = Field(description="Line number of the cause.")
    control_id: str = Field(description="An id from the control list.")
    reason: str = Field(description="Evidence from the code, in one or two sentences.")


class DetectionResult(_Strict):
    findings: list[DetectedIssue]

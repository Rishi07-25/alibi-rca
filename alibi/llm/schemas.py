"""Response schemas. Every LLM reply is validated against one of these before it is used.

None of them has a confidence field: the LLM cannot set confidence. Extra fields are dropped.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class _Out(BaseModel):
    model_config = ConfigDict(extra="ignore")


class ToolCall(_Out):
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    reason: str = ""


class Hypothesis(_Out):
    suspect_id: str
    statement: str = Field(max_length=600)
    confirm_if: str = Field(max_length=400)
    rule_out_if: str = Field(max_length=400)


class HypothesesOut(_Out):
    hypotheses: list[Hypothesis] = Field(min_length=1, max_length=5)
    tool_calls: list[ToolCall] = Field(default_factory=list, max_length=8)


class ToolPlanOut(_Out):
    tool_calls: list[ToolCall] = Field(default_factory=list, max_length=8)
    done: bool = False
    reason: str = ""


class Quote(_Out):
    evidence_id: str
    text: str = Field(max_length=300)


class ChainStep(_Out):
    text: str = Field(max_length=500)
    evidence_ids: list[str] = Field(min_length=1)
    quote: Quote | None = None


class Rejection(_Out):
    suspect_id: str
    reason: str = Field(max_length=400)
    evidence_ids: list[str] = Field(default_factory=list)


class MissingItem(_Out):
    item: str = Field(max_length=200)
    impact: str = Field(max_length=300)


class DiagnosisOut(_Out):
    root_cause_suspect_id: str | None
    what: str = Field(max_length=600)
    where: str = Field(max_length=300)
    why: str = Field(max_length=800)
    root_cause_evidence_ids: list[str] = Field(default_factory=list)
    root_cause_quote: Quote | None = None
    causal_chain: list[ChainStep] = Field(default_factory=list, max_length=8)
    rejected: list[Rejection] = Field(default_factory=list)
    missing_evidence: list[MissingItem] = Field(default_factory=list)
    needs_more_evidence: bool = False


class LeadCandidate(_Out):
    line: int
    effect: str = Field(default="", max_length=400)


class LeadOut(_Out):
    """Line numbers, not quotes: the model can only point at evidence it was shown."""

    failure: str = Field(default="", max_length=600)
    candidates: list[LeadCandidate] = Field(default_factory=list, max_length=45)
    cause: int = Field(default=0, ge=0)
    effect: int = Field(default=0, ge=0)
    why: str = Field(default="", max_length=600)


class BaselineOut(_Out):
    verdict: str
    root_cause_id: str | None
    explanation: str = Field(max_length=800)
    evidence_ids: list[str] = Field(default_factory=list)
    confidence: str = Field(pattern="^(high|medium|low)$")
    tool_calls: list[ToolCall] = Field(default_factory=list, max_length=8)

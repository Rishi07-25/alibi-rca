"""The incident package: the one output every other output is generated from. Its JSON schema is published
at schemas/package.schema.json and checked by a test."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "1.0"


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CheckOut(_M):
    result: Literal["for", "against", "neutral", "unknown"]
    detail: str
    evidence_ids: list[str]


class SuspectOut(_M):
    id: str
    kind: str
    source: str
    component: str | None
    ts_utc: str | None
    ts_original: str | None
    summary: str
    playbook: str
    checks: dict[str, CheckOut]
    score: float
    loudness: int = Field(description="error lines attached; recorded, never scored")
    status: Literal["root_cause", "contributor", "rejected", "open"]
    reason: str
    evidence_ids: list[str]


class EvidenceOut(_M):
    id: str
    source: str
    kind: str
    text: str
    line_start: int | None
    line_end: int | None
    context_start: int | None
    context: list[str]
    derived_from: list[str]


class TimelineOut(_M):
    ts_utc: str
    ts_original: str | None
    source: str
    kind: str
    component: str | None
    text: str
    evidence_id: str


class ChainStepOut(_M):
    text: str
    evidence_ids: list[str]


class RootCauseOut(_M):
    suspect_id: str
    kind: str
    component: str | None
    summary: str
    what: str
    where: str
    why: str
    evidence_ids: list[str]


class ReplaySuspectOut(_M):
    suspect_id: str
    action: str
    target: str
    undo_value: float
    inject_value: float
    undo_recovery: float
    inject_recreation: float
    passes: bool


class ReplayOut(_M):
    status: str
    detail: str
    threshold: float
    broken_value: float | None
    healthy_value: float | None
    observed_value: float | None
    faithful: bool
    per_suspect: list[ReplaySuspectOut]
    pairs: list[dict[str, Any]]
    not_replayable: list[str]
    unmatched_manifest_entries: list[str]
    sandbox_runs: int


class Package(_M):
    schema_version: str = SCHEMA_VERSION
    incident: dict[str, Any]
    mode: Literal["full", "no_replay", "reduced_no_llm", "reduced_no_llm_no_replay"]
    mode_note: str
    verdict: Literal["incident", "false_alarm", "insufficient_data"]
    verdict_reason: str
    verdict_evidence: list[str]
    domain: dict[str, str]
    severity: dict[str, str]
    first_affected_component: dict[str, str | None]
    symptom: dict[str, Any]
    root_cause: RootCauseOut | None
    causal_chain: list[ChainStepOut]
    confidence: dict[str, Any]
    contributors: list[dict[str, Any]]
    rejected_suspects: list[dict[str, Any]]
    suspects: list[SuspectOut]
    hypotheses: list[dict[str, Any]]
    replay: ReplayOut | None
    missing_evidence: list[dict[str, str]]
    flagged_text: list[dict[str, str]]
    removed_claims: list[dict[str, str]]
    timeline: list[TimelineOut]
    blast_radius: dict[str, Any]
    alerts: dict[str, list[str]]
    loops: list[dict[str, Any]]
    evidence: list[EvidenceOut]
    budget: dict[str, Any]
    usage: dict[str, Any]
    reproducibility: dict[str, Any]
    bundle_notes: dict[str, Any]
    recommendation: None = None
    recommendation_reason: Literal["Level 2"] = "Level 2"
    review_state: Literal["awaiting_human_review"] = "awaiting_human_review"


def package_json_schema() -> dict[str, Any]:
    return Package.model_json_schema()

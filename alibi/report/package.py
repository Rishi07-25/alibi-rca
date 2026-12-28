"""The incident package: the one output every other output is generated from. Its JSON schema is published
at schemas/package.schema.json and checked by a test."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "2.0"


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


class HumanGate(_M):
    """Every package stops here. The agent can only create the gate in this state; the types allow nothing else,
    so it cannot approve, reject or mark anything as applied. A person's decision is kept in review.json, which the
    agent never reads or writes (alibi/review.py)."""

    state: Literal["awaiting_review"] = "awaiting_review"
    options: tuple[Literal["approve"], Literal["reject"], Literal["request_more_investigation"]] = (
        "approve",
        "reject",
        "request_more_investigation",
    )
    decision: None = None
    decided_by: None = None
    decided_at: None = None
    applied: Literal[False] = False
    note: str = "Alibi stops here. It cannot approve its own recommendation, and nothing is applied, even after approval."


class Cited(_M):
    text: str
    evidence_ids: list[str] = Field(default_factory=list)


class ProposedAction(_M):
    """One change a person could make. Alibi only describes it: the status has a single possible value."""

    status: Literal["proposed_not_applied"] = "proposed_not_applied"
    action: str
    change_type: Literal["code", "configuration", "infrastructure", "permission", "data", "wait", "escalation", "none"]
    title: str
    why: str
    fixes: str | None = Field(description="the suspect this action deals with")
    component: str | None
    repository_path: str | None = Field(description="file to change, when the evidence shows one")
    setting: str | None = None
    current_value: str | None = None
    proposed_value: str | None = None
    steps: list[str]
    patch: str | None = Field(default=None, description="unified diff, as text only")
    lines_changed: int | None = None
    made_by: Literal["our team", "someone outside the team"]
    owner: str | None = None
    evidence_ids: list[str]


class TableEffectOut(_M):
    table: str
    rows: int
    rows_changed: int
    rows_still_wrong: int
    rows_made_worse: int


class RehearsalOut(_M):
    """The proposed fix, tried on an offline copy of the pipeline. Nothing real was changed."""

    status: Literal["passed", "side_effects", "insufficient", "failed", "not_possible"]
    reason: str
    assumes: str | None = Field(default=None, description="what has to be true for the rehearsal to match reality")
    metric_before: float | None = None
    metric_after: float | None = None
    metric_healthy: float | None = None
    recovery: float | None = None
    threshold: float
    clears_alert: bool | None = None
    tables: list[TableEffectOut] = Field(default_factory=list)
    not_compared: list[str] = Field(default_factory=list)
    evidence_id: str | None = None


class Alternative(_M):
    title: str
    fixes: str | None
    outcome: str = Field(description="why it was not recommended")
    recovery: float | None = Field(default=None, description="share of the damage it undoes, when it was tested")
    evidence_ids: list[str]


class Risk(_M):
    risk: str
    mitigation: str
    evidence_ids: list[str] = Field(default_factory=list)


class RiskLevel(_M):
    level: Literal["LOW", "MEDIUM", "HIGH", "NONE"]
    set_by: str = "code (alibi/remediate/plan.py), from the factors listed"
    factors: list[str]


class AffectedComponent(_M):
    component: str
    role: Literal["changed", "recalculated", "reads the result"]
    tier: str | None = None
    customer_facing: bool | None = None
    sla: str | None = None
    owner: str | None = None


class Impact(_M):
    summary: str
    components: list[AffectedComponent]
    recalculate_from_utc: str | None
    recalculate_in_order: list[str]
    failed_runs_to_repeat: dict[str, int]
    if_nothing_is_done: str
    evidence_ids: list[str]


class ValidationCheck(_M):
    when: Literal["before the change", "after the change", "for the next day"]
    check: str
    pass_if: str
    evidence_ids: list[str] = Field(default_factory=list)


class Rollback(_M):
    needed: bool
    roll_back_if: list[str]
    steps: list[str]
    patch: str | None = None
    returns_to: str
    limits: str


class Recommendation(_M):
    decision: Literal["make_change", "confirm_first", "wait", "escalate", "no_change", "investigate_more"]
    headline: str
    set_by: str = "code (alibi/remediate/); a language model cannot add or edit a proposed change"
    status: Literal["proposed_not_applied"] = "proposed_not_applied"
    conditions: list[str] = Field(description="what has to be true before anyone makes the change")
    justification: list[Cited]
    actions: list[ProposedAction]
    rehearsal: RehearsalOut
    alternatives: list[Alternative]
    risk_level: RiskLevel
    risks: list[Risk]
    impact: Impact
    validation: list[ValidationCheck]
    rollback: Rollback
    next_steps: list[Cited] = Field(description="what to look at next when no change is proposed yet")


class ReviewerAnswer(_M):
    subject: str
    answer: str
    evidence_ids: list[str]


class ReviewRequest(_M):
    """Set when a person sent an earlier package back. The question comes from the reviewer, not from the bundle."""

    revision: int
    previous_package_sha256: str | None
    previous_result: str = Field(description="cause, confidence and decision of the package that was sent back")
    previous_bundle_digest: str | None
    previous_suspects: list[str]
    asked_by: str
    question: str
    answers: list[ReviewerAnswer]


class Package(_M):
    schema_version: str = SCHEMA_VERSION
    incident: dict[str, Any]
    mode: Literal["full", "model_when_needed", "no_replay", "reduced_no_llm", "reduced_no_llm_no_replay"]
    mode_note: str
    in_short: str = ""  # symptom, cause, proof and proposal in plain words, written by code
    verdict: Literal["incident", "false_alarm", "insufficient_data"]
    verdict_reason: str
    verdict_evidence: list[str]
    domain: dict[str, str]
    severity: dict[str, Any] = Field(description="level, reason, business_impact (catalogued components affected), evidence_ids")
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
    dependencies: dict[str, Any] = Field(description="upstream and downstream components of the alerting component, from lineage")
    alerts: dict[str, list[str]] = Field(
        description="grouped (related, same window), duplicates (repeat notifications), unrelated"
    )
    assumptions: list[dict[str, str]] = Field(
        description="what the conclusion relies on but the evidence did not confirm; kept apart from confirmed findings"
    )
    loops: list[dict[str, Any]]
    evidence: list[EvidenceOut]
    budget: dict[str, Any]
    usage: dict[str, Any]
    reproducibility: dict[str, Any]
    bundle_notes: dict[str, Any]
    recommendation: Recommendation
    changes_applied: Literal[False] = False
    review_request: ReviewRequest | None = None
    review_state: Literal["awaiting_human_review"] = "awaiting_human_review"
    human_gate: HumanGate = Field(default_factory=lambda: HumanGate())


def package_json_schema() -> dict[str, Any]:
    return Package.model_json_schema()

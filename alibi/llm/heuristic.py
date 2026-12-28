"""Reduced mode (--no-llm): code-only stand-ins for the three LLM steps.

They return the same schema objects the LLM would, built from code-computed checks, so the rest of the
pipeline (citation checker, confidence rules, report) runs unchanged. Their prose is templated and plain.
"""

from __future__ import annotations

from alibi.investigate.suspects import Suspect
from alibi.llm.schemas import ChainStep, DiagnosisOut, HypothesesOut, Hypothesis

_RULE_OUT = {
    "timing": "it happened after the symptom began",
    "lineage": "its component is not upstream of the symptom",
    "output": "its component's output stayed normal after it",
    "control": "peers outside its scope broke as well",
}


def hypotheses(ranked: list[Suspect], max_n: int) -> HypothesesOut:
    chosen = ranked[: max(1, min(max_n, len(ranked)))]
    hyps = []
    for s in chosen:
        unknown = [k for k, c in s.checks.items() if c.result == "unknown" and k in _RULE_OUT]
        hyps.append(
            Hypothesis(
                suspect_id=s.id,
                statement=f"{s.summary} ({s.kind} on {s.component or 'unknown component'}) caused the symptom"[:600],
                confirm_if="undo in replay recovers the symptom and inject recreates it"
                + (f"; or evidence for: {', '.join(unknown)}" if unknown else ""),
                rule_out_if="; ".join(_RULE_OUT.values()) + "; or undo leaves the symptom in place",
            )
        )
    return HypothesesOut(hypotheses=hyps)


def diagnosis(
    leader: Suspect | None,
    symptom: str,
    signal_evidence: str,
    chain_evidence: list[tuple[str, list[str]]],
    rejected: list[tuple[str, str, list[str]]],
    level_rule: str,
) -> DiagnosisOut:
    if leader is None:
        return DiagnosisOut(
            root_cause_suspect_id=None,
            what=f"Symptom: {symptom}. No suspect is supported by the evidence.",
            where="unknown",
            why=f"No root cause named: {level_rule}",
            causal_chain=[ChainStep(text=f"Symptom observed: {symptom}"[:500], evidence_ids=[signal_evidence])],
        )
    support = "; ".join(f"{k}: {c.detail}" for k, c in leader.checks.items() if c.result == "for")
    return DiagnosisOut(
        root_cause_suspect_id=leader.id,
        what=f"{leader.summary}"[:600],
        where=leader.component or "unknown component",
        why=(f"{support}." if support else "") + f" Confidence rule: {level_rule}"[:800],
        root_cause_evidence_ids=leader.evidence[:2],
        causal_chain=[ChainStep(text=t[:500], evidence_ids=ids) for t, ids in chain_evidence if ids],
        rejected=[{"suspect_id": sid, "reason": r[:400], "evidence_ids": ids} for sid, r, ids in rejected],  # type: ignore[misc]
    )

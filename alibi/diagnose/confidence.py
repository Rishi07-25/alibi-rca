"""The confidence rules. Code sets the level; nothing an LLM writes can change it.

PROVEN     replay is faithful, undo recovers >= threshold AND inject recreates >= threshold
SUPPORTED  no complete replay for this suspect, but a control comparison backs it, or the new error names what the
           change altered and the job worked in every run before it and in none after it
SUSPECTED  only timing and lineage match, with nothing against, or two suspects fit equally well
UNKNOWN    no suspect, or evidence missing or contradictory
"""

from __future__ import annotations

from dataclasses import dataclass

from alibi.investigate.suspects import UNMAPPED, Suspect
from alibi.replay.runner import ReplayResult

LEVELS = ("PROVEN", "SUPPORTED", "SUSPECTED", "UNKNOWN")


@dataclass(frozen=True)
class Confidence:
    level: str
    rule: str


def level_for(s: Suspect | None, replay: ReplayResult, threshold: float, pair: dict | None = None) -> Confidence:
    if s is None:
        return Confidence("UNKNOWN", "no suspect survived the checks")
    if pair is not None and pair.get("passes"):
        return Confidence(
            "PROVEN",
            f"pair replay: undo recovered {pair['undo_recovery']:.0%} and inject recreated "
            f"{pair['inject_recreation']:.0%} of the symptom (threshold {threshold:.0%} each)",
        )
    rep = next((r for r in replay.per_suspect if r.suspect_id == s.id), None)
    timing = s.checks.get("timing")
    too_late = timing is not None and timing.result == "against"  # what came after the symptom can't have caused it
    if rep is not None and replay.faithful and rep.passes and not too_late:
        return Confidence(
            "PROVEN",
            f"undo recovered {rep.undo_recovery:.0%} and inject recreated {rep.inject_recreation:.0%} "
            f"of the symptom (threshold {threshold:.0%} each)",
        )
    hard_against = [k for k in ("timing", "lineage", "control") if s.checks.get(k) and s.checks[k].result == "against"]
    if hard_against:
        return Confidence("UNKNOWN", f"contradictory evidence: the leading suspect fails the {', '.join(hard_against)} check")
    if rep is not None and replay.faithful and not rep.passes:
        return Confidence(
            "UNKNOWN",
            f"contradictory evidence: replay explains only {rep.undo_recovery:.0%} (undo) / "
            f"{rep.inject_recreation:.0%} (inject) of the symptom for the leading suspect",
        )
    control = s.checks.get("control")
    if control and control.result == "for":
        return Confidence("SUPPORTED", f"no complete replay; control comparison backs it: {control.detail}")
    timing, lineage, model = (s.checks.get(k) for k in ("timing", "lineage", "model"))
    # A model's word is a lead, not a test, so it never gets higher than this.
    if model and model.result == "for" and timing and timing.result == "for":
        return Confidence("SUSPECTED", f"not tested: {model.detail}")
    wording = s.checks.get("wording")
    if timing and timing.result == "for" and wording and wording.result == "for" and not s.against():
        if wording.decisive:
            return Confidence("SUPPORTED", f"no complete replay; before and after differ: {wording.detail}")
        return Confidence("SUSPECTED", f"not replayed and no control comparison, but {wording.detail}")
    if timing and timing.result == "for" and lineage and lineage.result == "for":
        if s.checks.get("output") and s.checks["output"].result == "against":
            return Confidence(
                "UNKNOWN",
                "contradictory evidence: timing and lineage match but the component's output stayed normal after the change",
            )
        return Confidence("SUSPECTED", "only timing and lineage match; not replayed and no control comparison")
    output = s.checks.get("output")
    unmapped = lineage is not None and lineage.detail in UNMAPPED
    if unmapped and timing and timing.result == "for" and output and output.result == "for" and not s.against():
        return Confidence("SUSPECTED", f"not replayed and no lineage links it, but {output.detail}")
    return Confidence("UNKNOWN", "evidence is missing: timing and lineage do not both support any suspect")

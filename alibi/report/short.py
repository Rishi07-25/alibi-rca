"""One short paragraph for someone who has ten seconds: what happened, what caused it, how that is known, what to do.

Code fills in the sentences from facts that are in the package anyway, so nothing here can say more than the evidence.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from alibi.agent import Run

_BLAME = {
    "PROVEN": "The cause is",
    "SUPPORTED": "The most likely cause, not proven by a replay, is",
    "SUSPECTED": "A possible cause, still to be confirmed, is",
}


def in_short(run: Run) -> str:
    det, rec = run.det, run.recommendation
    if det is None or rec is None or det.verdict == "insufficient_data":
        return "There is not enough evidence to say if anything is wrong. Nothing has been changed."
    if det.verdict == "false_alarm":
        return f"This is a false alarm: {det.reason}. Nothing has to be changed."
    said = [_symptom(run)]
    leader = run.leader
    if leader is None:
        said.append("The evidence does not show what caused it, so no cause is named and no fix is proposed.")
    else:
        where = f" in {leader.component}" if leader.component and leader.component not in leader.id else ""
        said.append(
            f"{_BLAME.get(run.confidence.level, 'A possible cause is')} {leader.id}{where}{_quoted(leader.summary, leader.id)}."
        )
        said += _proof(run)
        titles = " and ".join(a.title[:1].lower() + a.title[1:] for a in rec.actions)
        if titles:
            said.append(f"Proposed: {titles}{_rehearsed(rec.rehearsal.status)}.")
    return " ".join([*said, "Nothing has been changed: a person decides."])


def _symptom(run: Run) -> str:
    det = run.det
    assert det
    usual = (det.baseline or {}).get("median")
    if det.series is None or det.deviation is None or not isinstance(usual, float):
        return f"{(det.symptom or det.reason).rstrip(' .:')}."
    now = usual + det.deviation * abs(usual)
    part = f" for {det.series.segment}" if det.series.segment else ""
    since = f" from {det.onset:%d %b %H:%M} UTC" if det.onset else ""
    return f"{det.series.metric}{part} {'fell' if now < usual else 'rose'} to {now:.4g}{since}, where {usual:.4g} is usual."


def _quoted(summary: str, name: str) -> str:
    text = re.sub(r"\s+", " ", summary).strip()
    if not text or text == name:
        return ""
    return f" (“{text if len(text) <= 120 else text[:117].rstrip() + '...'}”)"


def _proof(run: Run) -> list[str]:
    found = next((x for x in run.replay.per_suspect if run.leader and x.suspect_id == run.leader.id), None)
    if run.confidence.level != "PROVEN" or not run.replay.faithful or found is None:
        return []
    return [
        f"In a local copy of the pipeline, undoing only this repaired {found.undo_recovery:.0%} of the damage, "
        f"and adding only this to a healthy copy caused {found.inject_recreation:.0%} of it."
    ]


def _rehearsed(status: str) -> str:
    return {
        "passed": ", which worked in a rehearsal on that copy",
        "not_possible": ", which could not be rehearsed",
    }.get(status, ", which did not pass its rehearsal and needs more work")

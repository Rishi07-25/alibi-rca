"""The model as a last resort: it points at a line of evidence that code could not connect, and code checks the choice.

It is asked only when the checks end without a named cause, or with nothing but an error. It reads the failure, and
numbered lines about what came before. It answers with a number, so it can't cite anything that is not there, and it
can't name the failure as its own cause. The line it picks becomes a suspect like any other, with the same checks. The
confidence rules never put it above SUSPECTED.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from alibi.gateway.injection import scan
from alibi.investigate.lineage import norm
from alibi.investigate.suspects import EXPLAINED_PENALTY, SYMPTOM_SOURCES, Check, Suspect
from alibi.llm.schemas import LeadOut
from alibi.timeutil import LEADING_TS, iso, parse_ts, template

if TYPE_CHECKING:
    from alibi.agent import Run

PROMPT = "leads.v3"
MAX_LINES = 45  # small enough for a model that runs on a laptop
MAX_LINE = 260
MAX_ERRORS = 5
CLOCK_SLACK = timedelta(minutes=15)
NOT_LOADED = ("unknown", "maintenance")  # files whose lines no reader turned into records


@dataclass(frozen=True)
class Line:
    ts: datetime | None
    evidence_id: str
    source: str
    text: str
    weight: int  # 0 is shown first when there are too many lines
    is_error: bool = False


def follow_lead(run: Run) -> bool:
    """Ask the model once. True when it named a line that holds up as a cause."""
    assert run.llm and run.det and run.gw and run.bundle
    onset = run.det.onset or (run.bundle.signal.observed_at if run.bundle.signal else None)
    errors, lines = _split(run, _lines(run, onset), onset)
    if not lines:
        return False
    out = run.llm.ask(
        PROMPT,
        LeadOut,
        "investigate",
        failure="\n".join([run.det.symptom or run.det.reason, *(f"{x.source}: {x.text}" for x in errors[:MAX_ERRORS])]),
        onset=iso(onset) or "unknown",
        lines="\n".join(f"{i}. {iso(x.ts) or 'no time'} {x.source}: {x.text}" for i, x in enumerate(lines, start=1)),
    )
    if out is None:
        return False
    cause = lines[out.cause - 1] if 0 < out.cause <= len(lines) else None
    effect = errors[0] if errors else None
    problem = "the model found no line that explains the failure" if cause is None else _add(run, cause, effect, out.why, onset)
    run.trace.step(
        "investigate",
        "model_lead_dropped" if problem else "model_lead_kept",
        problem or out.why,
        evidence_ids=[x.evidence_id for x in (cause, effect) if x],
    )
    return problem is None


def _add(run: Run, cause: Line, effect: Line | None, why: str, onset: datetime | None) -> str | None:
    """Turn the chosen line into a suspect, or say why it cannot be one."""
    assert run.gw and run.bundle and run.det
    if _instructs(run, cause):
        return "the cause line tried to instruct the agent"
    ids = [cause.evidence_id, *([effect.evidence_id] if effect else [])]
    check = Check("for", f"a model linked this line to the failure by its meaning: {why.strip().rstrip('.')}"[:400], ids)
    suspect = next((s for s in run.suspects if cause.evidence_id in s.evidence), None)
    if suspect is None:
        if cause.ts is None:
            return "the cause has no time, so it cannot be placed before the failure"
        if onset is not None and cause.ts > onset + CLOCK_SLACK:
            return "the cause came after the failure began"
        suspect = Suspect(
            id=f"line:{norm(cause.source)}:{cause.evidence_id.rsplit('#', 1)[-1]}",
            kind="other",
            source="model_lead",
            component=cause.source,
            node=run.graph.resolve(cause.source),
            ts=cause.ts,
            ts_raw=iso(cause.ts),
            summary=cause.text,
            evidence=[cause.evidence_id],
        )
        run.add_suspect(suspect)
    against = [k for k in ("timing", "lineage", "control") if suspect.checks[k].result == "against"]
    if against:
        if suspect.source == "model_lead":
            run.suspects.remove(suspect)
        return f"code ruled it out: {suspect.checks[against[0]].detail}"
    suspect.checks["model"] = check
    suspect.score += 2.0
    for s in run.suspects:  # the errors are now the effect of something that is named
        if s is not suspect and s.source in SYMPTOM_SOURCES and suspect.source not in SYMPTOM_SOURCES:
            s.score -= EXPLAINED_PENALTY
    return None


def _instructs(run: Run, x: Line) -> bool:
    """True when the line, or the record behind it, tries to instruct the agent. Such a line is never accepted as a lead.

    Flags name lines of a file, but a record of a structured file has an ID of its own, so both the text that would be
    put to the model and the whole item behind it are scanned here.
    """
    assert run.gw
    item = run.gw.store.resolve(x.evidence_id)
    texts = [f"{x.source}: {x.text}", item.text if item else ""]
    return any(f.evidence_id == x.evidence_id for f in run.gw.flags) or any(scan(x.evidence_id, t) for t in texts)


def _split(run: Run, lines: list[Line], onset: datetime | None) -> tuple[list[Line], list[Line]]:
    """The errors that only say that something failed, and what came before. A line from after the start is neither."""
    assert run.bundle and run.playbooks
    sig = run.bundle.signal
    own = norm(sig.component) if sig else ""
    errors, before = [], []
    for x in lines:
        late = onset is not None and x.ts is not None and x.ts >= onset - CLOCK_SLACK
        if x.is_error and (norm(x.source) == own or late or not run.playbooks.states_reason(x.text)):
            errors.append(x)
        elif onset is None or x.ts is None or x.ts <= onset + CLOCK_SLACK:
            before.append(x)
    return errors, before


def _lines(run: Run, onset: datetime | None) -> list[Line]:
    """What the model gets to read: little, varied and in time order."""
    assert run.bundle and run.gw
    rows = []
    for s in run.ranked():
        if s.source in ("change", "event") and not any(s.checks[k].result == "against" for k in ("timing", "lineage", "control")):
            rows.append(Line(s.ts, s.evidence[0], s.component or "change", _cut(s.summary), 0))
    seen: dict[tuple[str, str], list] = {}
    for ln in run.bundle.logs:
        if ln.ts and (onset is None or ln.ts <= onset + timedelta(hours=1)):
            seen.setdefault((norm(ln.component), template(ln.message)), []).append(ln)
    for group in seen.values():
        first, loud = group[0], group[0].level in ("WARN", "ERROR", "CRITICAL")
        if loud or len(group) <= 2:
            again = f" (repeated {len(group)} times)" if len(group) > 1 else ""
            text = f"{first.level} {_cut(first.message)}{again}"
            rows.append(Line(first.ts, first.evidence_id, first.component or "log", text, 1 if loud else 2, is_error=loud))
    seen_runs: set[tuple[str, str]] = set()
    for r in run.bundle.runs:
        if r.error and (r.job, template(r.error)) not in seen_runs and not any(r.evidence_id == x.evidence_id for x in rows):
            seen_runs.add((r.job, template(r.error)))
            rows.append(Line(r.started_at, r.evidence_id, r.job, f"run {r.status}: {_cut(r.error)}", 1, is_error=True))
    rows += _unread_lines(run)
    rows.sort(key=lambda x: x.weight)
    late = onset + timedelta(hours=1) if onset else None
    kept = [x for x in rows if x.ts is None or late is None or x.ts <= late][:MAX_LINES]
    return sorted(kept, key=lambda x: (x.ts is None, x.ts, x.evidence_id) if x.ts else (True, datetime.max, x.evidence_id))


def _unread_lines(run: Run) -> list[Line]:
    assert run.bundle and run.gw
    out = []
    for note in run.bundle.files:
        if note.kind not in NOT_LOADED:
            continue
        for i, line in enumerate(run.gw.read_text(note.path).splitlines()[:25], start=1):
            text = line.strip()
            if not any(c.isalpha() for c in text):
                continue
            m = LEADING_TS.match(text)
            ts = parse_ts(m.group("ts"))[0] if m else None
            name = note.path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
            out.append(Line(ts, f"{note.path}#L{i}", name, _cut(text[m.end() :].strip(" ,:-") if m else text), 1))
    return out


def _cut(text: str) -> str:
    return " ".join(text.split())[:MAX_LINE]

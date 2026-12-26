"""The model as a last resort: it points at evidence that code could not connect, and code checks what it points at.

It is asked only when the checks end without a named cause. A lead has to quote the evidence word for word, for the
cause and for its effect, and the cause has to come before the failure. A lead that passes becomes a suspect like any
other and goes through the same checks. The confidence rules never put it above SUSPECTED.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from alibi.investigate.lineage import norm
from alibi.investigate.suspects import Check, Suspect
from alibi.llm.schemas import Lead, LeadsOut
from alibi.timeutil import LEADING_TS, iso, parse_ts, template

if TYPE_CHECKING:
    from alibi.agent import Run

PROMPT = "leads.v1"
MAX_CHARS = 9000  # small enough for a model that runs on a laptop
MIN_QUOTE = 6
CLOCK_SLACK = timedelta(minutes=15)


def follow_leads(run: Run) -> int:
    """Ask the model once and add the leads that hold up. Returns how many did."""
    assert run.llm and run.det and run.gw and run.bundle
    onset = run.det.onset or (run.bundle.signal.observed_at if run.bundle.signal else None)
    changes, lines, files = _changes(run), _lines(run, onset), _files(run)
    if not (changes or lines or files):
        return 0
    out = run.llm.ask(
        PROMPT,
        LeadsOut,
        "investigate",
        symptom=run.det.symptom or run.det.reason,
        onset=iso(onset) or "unknown",
        reason=run.confidence.rule,
        changes=changes or "none recorded",
        lines=lines or "none",
        files=files or "none",
    )
    kept = 0
    for lead in out.leads if out else []:
        problem = _add(run, lead, onset)
        kept += problem is None
        run.trace.step(
            "investigate",
            "model_lead_kept" if problem is None else "model_lead_dropped",
            problem or lead.why,
            cause=lead.cause_id,
            effect=lead.effect_id,
        )
    return kept


def _add(run: Run, lead: Lead, onset: datetime | None) -> str | None:
    """Check one lead and turn it into a suspect. Returns why it was dropped, or None."""
    assert run.gw and run.bundle and run.det
    for eid, quote, role in ((lead.cause_id, lead.cause_quote, "cause"), (lead.effect_id, lead.effect_quote, "effect")):
        if len(quote.strip()) < MIN_QUOTE:
            return f"the {role} quote is too short to check"
        if not run.gw.store.exists(eid) or not run.gw.store.contains_quote(eid, quote):
            return f"the {role} quote is not in the evidence it names"
    if lead.cause_id == lead.effect_id and lead.cause_quote == lead.effect_quote:
        return "cause and effect are the same words"
    if any(f.evidence_id == lead.cause_id for f in run.gw.flags):
        return "the cause line tried to instruct the agent"
    check = Check("for", f"a model linked it to the failure, and both quotes are in the evidence: {lead.why}"[:400])
    check.evidence = [lead.cause_id, lead.effect_id]
    known = next((s for s in run.suspects if lead.cause_id in s.evidence), None)
    if known is not None:
        against = [k for k in ("timing", "lineage", "control") if known.checks[k].result == "against"]
        if against:
            return f"code already ruled {known.id} out: {known.checks[against[0]].detail}"
        known.checks["model"] = check
        known.score += 2.0
        return None
    ts, component = _when_and_where(run, lead.cause_id)
    if ts is None:
        return "the cause has no time, so it cannot be placed before the failure"
    if onset is not None and ts > onset + CLOCK_SLACK:
        return "the cause came after the failure began"
    s = Suspect(
        id=f"lead:{norm(component) or 'evidence'}:{lead.cause_id.rsplit('#', 1)[-1]}",
        kind="other",
        source="model_lead",
        component=component,
        node=run.graph.resolve(component),
        ts=ts,
        ts_raw=iso(ts),
        summary=lead.cause_quote[:300],
        evidence=[lead.cause_id],
    )
    run.add_suspect(s)
    if any(s.checks[k].result == "against" for k in ("timing", "lineage")):
        run.suspects.remove(s)
        return f"code ruled it out: {'; '.join(s.checks[k].detail for k in s.against())}"
    s.checks["model"] = check
    s.score += 2.0
    return None


def _when_and_where(run: Run, eid: str) -> tuple[datetime | None, str | None]:
    assert run.bundle and run.gw
    for ln in run.bundle.logs:
        if ln.evidence_id == eid:
            return ln.ts, ln.component
    for r in run.bundle.runs:
        if r.evidence_id == eid:
            return r.started_at, r.job
    item = run.gw.store.resolve(eid)
    m = LEADING_TS.search(item.text.strip()) if item else None
    return (parse_ts(m.group("ts"))[0] if m else None), (item.source.rsplit("/", 1)[-1].rsplit(".", 1)[0] if item else None)


# --- what the model gets to read: little, varied, and with its evidence IDs --------------------------------------


def _changes(run: Run) -> str:
    rows = []
    for s in run.ranked():
        if s.source not in ("change", "event"):
            continue
        against = [s.checks[k].detail for k in s.against()]
        ruled = f" (ruled out: {against[0]})" if against else ""
        rows.append(f"[{s.evidence[0]}] {iso(s.ts)} {s.component or ''}: {s.summary[:400]}{ruled}")
    return "\n".join(rows)[: MAX_CHARS // 3]


def _lines(run: Run, onset: datetime | None) -> str:
    """One line per wording: errors and warnings first, then wordings that are new shortly before the failure."""
    assert run.bundle
    seen: dict[tuple[str, str], list] = {}
    for ln in run.bundle.logs:
        if ln.ts and (onset is None or ln.ts <= onset + timedelta(hours=1)):
            seen.setdefault((norm(ln.component), template(ln.message)), []).append(ln)
    loud, rare = [], []
    for group in seen.values():
        first = group[0]
        times = f" (x{len(group)}, until {iso(group[-1].ts)})" if len(group) > 1 else ""
        text = f"[{first.evidence_id}] {iso(first.ts)} {first.level} {first.component}: {first.message[:300]}{times}"
        if first.level in ("WARN", "ERROR", "CRITICAL"):
            loud.append((first.ts, text))
        elif len(group) <= 2:
            rare.append((first.ts, text))
    runs = [
        (r.started_at, f"[{r.evidence_id}] {iso(r.started_at)} run of {r.job} {r.status}: {r.error[:200]}")
        for r in run.bundle.runs
        if r.started_at and r.error
    ][:5]
    near = sorted(rare, key=lambda x: abs((x[0] - onset).total_seconds()) if onset else 0)[:25]
    picked = sorted([*loud[:30], *runs, *near], key=lambda x: x[0])
    return "\n".join(t for _, t in picked)[: MAX_CHARS // 2]


def _files(run: Run) -> str:
    assert run.bundle and run.gw
    out, room = [], MAX_CHARS // 3
    for note in run.bundle.files:
        if note.kind != "unknown" or room <= 0:
            continue
        lines = run.gw.read_text(note.path).splitlines()[:40]
        for i, line in enumerate(lines, start=1):
            if line.strip() and room > 0:
                row = f"[{note.path}#L{i}] {line[:300]}"
                out.append(row)
                room -= len(row)
    return "\n".join(out)

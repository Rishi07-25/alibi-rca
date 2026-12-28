"""The last stage: recommend what should change, rehearse it, and stop at the human gate. Code only, no model.

The rules, in order:
* no incident: recommend no change;
* no named cause: recommend what to look at next, never a change;
* a named cause: take the playbook's options in order, rehearse each one that fits, and recommend the first that
  passes. A cause that is only SUSPECTED gets a conditional change: confirm first.

Every action is a description. There is no code in Alibi that could carry one out.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from alibi.diagnose.citations import Claim, check_claims
from alibi.diagnose.severity import assess_severity, business_impact
from alibi.investigate.lineage import norm
from alibi.investigate.suspects import Suspect
from alibi.remediate.options import Candidate, Facts, build, fitting, gather, onset_text, owner_of
from alibi.remediate.patch import has_masked_values
from alibi.remediate.rehearse import Rehearsal, Stage
from alibi.replay.runner import SuspectReplay
from alibi.replay.sandbox import OutOfTime
from alibi.report.package import (
    AffectedComponent,
    Alternative,
    Cited,
    Impact,
    Recommendation,
    RehearsalOut,
    Risk,
    RiskLevel,
    Rollback,
    TableEffectOut,
    ValidationCheck,
)
from alibi.timeutil import iso

if TYPE_CHECKING:
    from alibi.agent import Run

NOTHING_CHANGES = ("wait_for_provider", "escalate")  # nothing on our side is touched
MATERIAL = 0.02  # a leftover contributor explaining at least this share is mentioned as a risk


@dataclass
class Plan:
    """A set of actions that together deal with the cause, and how it did in rehearsal."""

    candidates: list[Candidate]
    rehearsal: Rehearsal

    @property
    def main(self) -> Candidate:
        return self.candidates[0]


@dataclass
class _Work:
    run: Run
    deadline: float
    stage: Stage | None
    facts: dict[str, Facts] = field(default_factory=dict)
    alternatives: list[Alternative] = field(default_factory=list)

    def about(self, s: Suspect) -> Facts:
        if s.id not in self.facts:
            self.facts[s.id] = gather(self.run, s)
        return self.facts[s.id]


def _share(x: SuspectReplay) -> float:
    """How much of the damage a suspect accounts for. A bigger fault can hide a smaller one from the undo test alone:
    undoing the small one changes nothing until the big one is fixed. So the inject test counts as well."""
    return max(x.undo_recovery, x.inject_recreation)


def recommend(run: Run, deadline: float) -> Recommendation:
    det = run.det
    if det is None or det.verdict != "incident" or run.leader is None:
        return _no_change(run) if det is not None and det.verdict == "false_alarm" else _investigate_more(run)
    work = _Work(run, deadline, _stage(run, deadline))
    plan = _choose(work, run.leader)
    run.rehearsal_runs = work.stage.runs if work.stage else 0
    return _write(work, run.leader, plan)


def _stage(run: Run, deadline: float) -> Stage | None:
    kit, sig = run.replay.kit, run.bundle.signal if run.bundle else None
    if kit is None or not run.replay.faithful:
        return None
    drop = (run.det.deviation or -1) < 0 if run.det else True
    return Stage(kit, run.opts.config, sig.threshold if sig else None, drop, deadline)


# --- choosing -------------------------------------------------------------------------------------------------


def _choose(work: _Work, leader: Suspect) -> Plan:
    run = work.run
    assert run.playbooks
    onset = onset_text(run)
    options = fitting(run.playbooks.get(leader.playbook).remediation, work.about(leader))
    if not options:  # a class without a fitting option of its own uses the fallback's
        options = fitting(run.playbooks.fallback.remediation, work.about(leader))
    others = [_first_option(work, run_suspect) for run_suspect in run.suspects if run_suspect.id in run.joint]
    tried = [
        Plan([build(o, work.about(leader), onset), *others], _rehearse(work, o.action, leader, others, onset)) for o in options
    ]
    best = next((p for p in tried if p.rehearsal.status in ("passed", "not_possible")), None)
    if best is None:
        best = max(tried, key=lambda p: (-p.rehearsal.rows_made_worse, p.rehearsal.recovery or 0.0))
    best = _clear_the_alert(work, best)
    for p in tried:
        run.trace.step(
            "recommend",
            "option_rehearsed" if p.rehearsal.recovery is not None else "option_considered",
            p.rehearsal.reason,
            option=p.main.action.title,
            result=p.rehearsal.status,
            recovery=p.rehearsal.recovery,
            chosen=p.main is best.main,
        )
        if p.main is not best.main:
            work.alternatives.append(_second_choice(p, best))
    work.alternatives += _wrong_targets(run, best)
    return best


def _first_option(work: _Work, s: Suspect) -> Candidate:
    books = work.run.playbooks
    assert books
    facts = work.about(s)
    options = fitting(books.get(s.playbook).remediation, facts) or fitting(books.fallback.remediation, facts)
    return build(options[0], facts, onset_text(work.run))


def _rehearse(work: _Work, action: str, leader: Suspect, others: list[Candidate], onset: str | None) -> Rehearsal:
    if work.stage is None:
        return Rehearsal("not_possible", f"no rehearsal: {work.run.replay.detail}")
    if action == "escalate":
        return Rehearsal("not_possible", "a hand-over changes nothing, so there is nothing to rehearse")
    adapted = action == "adapt_input"
    undo = ([] if adapted else [leader.id]) + [sid for c in others for sid in c.undo]
    adapter = work.about(leader).adapter
    adapters = ([adapter] if adapted and adapter else []) + [a for c in others for a in c.adapters]
    try:
        return work.stage.rehearse(undo, adapters)
    except OutOfTime as exc:
        return Rehearsal("not_possible", f"no rehearsal: {exc}")


def _clear_the_alert(work: _Work, plan: Plan) -> Plan:
    """If the metric would still be past the alert threshold, add the fewest further fixes that bring it back."""
    run, r = work.run, plan.rehearsal
    if work.stage is None or r.status != "passed" or r.clears_alert is not False:
        return plan
    done = {c.facts.suspect.id for c in plan.candidates}
    by_id = {s.id: s for s in run.suspects}
    left = sorted((x for x in run.replay.per_suspect if x.suspect_id not in done), key=lambda x: -_share(x))
    extra: list[Candidate] = []
    for x in left:
        if _share(x) < MATERIAL or x.suspect_id not in by_id:
            break
        extra.append(_first_option(work, by_id[x.suspect_id]))
        both = [*plan.candidates, *extra]
        try:
            wider = work.stage.rehearse([i for c in both for i in c.undo], [a for c in both for a in c.adapters])
        except OutOfTime:
            break
        if wider.status == "passed" and wider.clears_alert:
            return Plan(both, wider)
    return plan


def _second_choice(p: Plan, best: Plan) -> Alternative:
    r = p.rehearsal
    if r.status in ("insufficient", "side_effects", "failed"):
        outcome = f"Rejected in rehearsal: {r.reason}."
    elif r.status == "passed":
        outcome = "It also passes in rehearsal. Kept as the second choice, because the recommended change comes first in the playbook for this kind of failure."
    else:
        outcome = "Kept as the second choice."
    return Alternative(
        title=p.main.action.title,
        fixes=p.main.action.fixes,
        outcome=f"{outcome} It fits when {p.main.option.why}." if r.status in ("passed", "not_possible") else outcome,
        recovery=r.recovery,
        evidence_ids=p.main.action.evidence_ids,
    )


def _wrong_targets(run: Run, best: Plan) -> list[Alternative]:
    """What acting on the other suspects would have achieved. The loudest ones come first."""
    done = {c.facts.suspect.id for c in best.candidates}
    results = {x.suspect_id: x for x in run.replay.per_suspect} if run.replay.faithful else {}
    out = []
    for s in sorted(run.suspects, key=lambda s: (-s.loudness, s.id not in results, -s.score)):
        if s.id in done or s.source == "data_shift":
            continue
        x = results.get(s.id)
        if x is not None:
            outcome = (
                f"Undoing it alone moves the metric only to {x.undo_value:.4g}, which is {x.undo_recovery:.0%} of the damage."
            )
            ev = [run.replay.evidence_id] if run.replay.evidence_id else s.evidence[:1]
        else:
            outcome, ev = f"Not the cause: {_reason_against(s)}.", s.all_evidence()[:2]
        loud = f" It is the loudest suspect, with {s.loudness} error lines." if s.loudness and not out else ""
        out.append(
            Alternative(
                title=f"Act on {s.id} instead ({s.summary[:90]})",
                fixes=s.id,
                outcome=outcome + loud,
                recovery=x.undo_recovery if x else None,
                evidence_ids=ev,
            )
        )
    return out[:4]


def _reason_against(s: Suspect) -> str:
    against = s.against()
    return s.checks[against[0]].detail if against else "the evidence against the recommended target is stronger"


# --- writing --------------------------------------------------------------------------------------------------


def _write(work: _Work, leader: Suspect, plan: Plan) -> Recommendation:
    run, r, main = work.run, plan.rehearsal, plan.main
    level = run.confidence.level
    out = _rehearsal_out(run, plan)
    impact = _impact(run, plan)
    failed = r.status in ("insufficient", "side_effects", "failed")
    kind = main.action.change_type
    decision = (
        "wait"
        if kind == "wait"
        else "escalate"
        if main.action.action == "escalate" or (failed and level == "PROVEN")
        else "make_change"
    )
    if level == "SUSPECTED":
        decision = "confirm_first"
    conditions = []
    if level == "SUSPECTED":
        fits = f"{run.tied.id} fits the evidence just as well." if run.tied else "So far only its timing and place fit."
        conditions.append(f"First confirm that {leader.id} is the cause. {fits}")
    elif level == "SUPPORTED":
        conditions.append(
            "The cause is well supported but not proven. Change the smallest part first and check it before the rest."
        )
    if failed:
        conditions.append(f"No option passed the rehearsal ({r.reason}). A person has to work out a better fix.")
    if any(c.action.made_by != "our team" for c in plan.candidates):
        conditions.append("Someone outside the team has to act, so agree on the timing with them.")
    if any(c.action.patch and has_masked_values(c.action.patch) for c in plan.candidates):
        conditions.append("The patch contains masked values such as <EMAIL_1>. Fill them in from the real file before using it.")
    conditions.append("A person approves this package, and the change goes through the normal review and release.")
    factors, risk_level = _risk_level(run, plan, impact)
    return Recommendation(
        decision=decision,  # type: ignore[arg-type]
        headline=_headline(decision, leader, plan),
        conditions=conditions,
        justification=_justify(run, leader, plan, out),
        actions=[c.action for c in plan.candidates],
        rehearsal=out,
        alternatives=work.alternatives,
        risk_level=RiskLevel(level=risk_level, factors=factors),  # type: ignore[arg-type]
        risks=_risks(run, plan, out.evidence_id),
        impact=impact,
        validation=_validation(run, leader, plan, out),
        rollback=_rollback(run, plan),
        next_steps=_ways_to_confirm(run, leader) if decision == "confirm_first" else [],
    )


def _headline(decision: str, leader: Suspect, plan: Plan) -> str:
    title = " and ".join(_lower_first(c.action.title) if i else c.action.title for i, c in enumerate(plan.candidates))
    if decision == "confirm_first":
        title = f"Confirm that {leader.id} is the cause. If it is: {_lower_first(title)}"
    r = plan.rehearsal
    if r.status == "passed" and r.before is None:
        return f"{title}. In rehearsal the pipeline ran to its end again; before, it stopped with production's error."
    if r.status == "passed":
        return (
            f"{title}. In rehearsal the metric went from {r.before:.4g} to {r.after:.4g}, and no row that was right became wrong."
        )
    if plan.main.action.action in NOTHING_CHANGES:
        return f"{title}."
    if r.status == "not_possible":
        return f"{title}. It could not be rehearsed, so check it on a small part first."
    return f"{title}. It did not pass the rehearsal, so it needs more work."


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:]


def _rehearsal_out(run: Run, plan: Plan) -> RehearsalOut:
    r = plan.rehearsal
    eid = None
    if r.recovery is not None and run.gw:
        lines = [f"fix rehearsal: {'; '.join(c.action.title for c in plan.candidates)}", r.reason]
        lines += [
            f"{t.table}: {t.rows} rows, {t.rows_changed} changed, {t.rows_still_wrong} still differ from healthy, {t.rows_made_worse} made worse"
            for t in r.tables
        ]
        eid = run.gw.store.derived("rehearsal", "\n".join(lines), [run.replay.evidence_id] if run.replay.evidence_id else [])
    assumes = "; ".join(dict.fromkeys(c.assumes for c in plan.candidates if c.assumes)) or None
    return RehearsalOut(
        status=r.status,  # type: ignore[arg-type]
        reason=r.reason,
        assumes=assumes if r.recovery is not None else None,
        metric_before=r.before,
        metric_after=r.after,
        metric_healthy=r.healthy,
        recovery=r.recovery,
        threshold=run.opts.config.confidence.replay_threshold,
        clears_alert=r.clears_alert,
        tables=[TableEffectOut(**vars(t)) for t in r.tables],
        not_compared=r.not_compared,
        evidence_id=eid,
    )


def _justify(run: Run, leader: Suspect, plan: Plan, out: RehearsalOut) -> list[Cited]:
    replayed = [run.replay.evidence_id] if run.replay.evidence_id and run.confidence.level == "PROVEN" else []
    support = [e for k in leader.supports() for e in leader.checks[k].evidence[:1]]
    claims = [
        Claim(
            "context",
            f"{leader.id} is the cause ({run.confidence.level}): {run.confidence.rule}",
            leader.evidence[:2] + replayed + support[:2],
        )
    ]
    for c in plan.candidates:
        a = c.action
        claims.append(Claim("context", f"{a.title}: {a.why}", a.evidence_ids))
        if a.lines_changed is not None and a.action != "adapt_input":
            claims.append(
                Claim("context", f"It is a small change: {a.lines_changed} lines in {a.repository_path}", a.evidence_ids)
            )
    if out.evidence_id:
        claims.append(Claim("context", f"Rehearsal: {out.reason}", [out.evidence_id]))
    assert run.gw
    checked = check_claims(claims, run.gw.store)
    for claim, why in checked.removed:
        run.removed_claims.append({"text": claim.text[:300], "reason": why})
        run.trace.step("recommend", "claim_removed", why, role=claim.role)
    return [Cited(text=c.text, evidence_ids=list(dict.fromkeys(c.evidence_ids))) for c in checked.kept]


# --- impact, risk, validation, rollback -----------------------------------------------------------------------


def _impact(run: Run, plan: Plan | None) -> Impact:
    det, bundle, graph = run.det, run.bundle, run.graph
    assert det and bundle
    onset = iso(det.onset) if det.onset else None
    signal = det.signal_node
    start = plan.main.facts.suspect.node if plan else signal
    changed = {norm(c.facts.suspect.component) for c in plan.candidates} if plan else set()
    feeds = {n for n, _ in graph.upstream(signal)} if signal else set()
    order = _in_order(run, start)
    catalog = {norm(e.component): e for e in bundle.catalog}
    components = []
    for n in order:
        name = graph.display(n) or n
        entry = catalog.get(norm(name))
        role = "changed" if n == start or norm(name) in changed else "recalculated" if n in feeds else "reads the result"
        components.append(
            AffectedComponent(
                component=name,
                role=role,  # type: ignore[arg-type]
                tier=entry.tier if entry else None,
                customer_facing=entry.customer_facing if entry else None,
                sla=entry.sla if entry else None,
                owner=entry.owner if entry else None,
            )
        )
    severity = assess_severity(run)
    failed: dict[str, int] = {}
    evidence = list(severity["evidence_ids"])
    for c in plan.candidates if plan else []:
        failed |= c.facts.failed_jobs
        evidence += c.facts.failed_evidence
    readers = [c.component for c in components if c.role == "reads the result"]
    if plan:
        summary = f"The change is made in {plan.main.action.component or 'what that line describes'}"
        redo = len([c for c in components if c.role == "recalculated"])
        summary += f"; {redo} component(s) after it have to be recalculated" if redo else ""
        summary += f"; {', '.join(readers)} read the corrected numbers" if readers else ""
    else:
        summary = "No change is proposed, so nothing would be affected by one"
    hours = severity.get("duration_hours")
    waiting = f"The incident stays open at {severity['level']}"
    waiting += f", {hours:.1f} h old when the alert fired" if hours is not None else ""
    waiting += f", and {', '.join(readers)} keep showing wrong numbers" if readers else ""
    return Impact(
        summary=summary + ".",
        components=components,
        recalculate_from_utc=onset if plan else None,
        recalculate_in_order=[c.component for c in components if c.role != "changed"] if plan else [],
        failed_runs_to_repeat=failed,
        if_nothing_is_done=waiting + ".",
        evidence_ids=list(dict.fromkeys(evidence))[:6],
    )


def _in_order(run: Run, start: str | None) -> list[str]:
    """``start`` and everything downstream, each after all of its inputs (so it is a safe order to recalculate in)."""
    if not start or start not in run.graph.names:
        return []
    nodes = {start, *(n for n, _ in run.graph.downstream(start))}
    order: list[str] = []
    while len(order) < len(nodes):
        ready = [n for n in sorted(nodes) if n not in order and not (run.graph.up.get(n, set()) & nodes) - set(order)]
        order += ready or [n for n in sorted(nodes) if n not in order]  # a cycle: keep the rest in name order
    return order


def _risk_level(run: Run, plan: Plan, impact: Impact) -> tuple[list[str], str]:
    points = 0
    factors = []

    def add(n: int, text: str) -> None:
        nonlocal points
        points += n
        factors.append(text)

    if run.confidence.level != "PROVEN":
        add(2 if run.confidence.level == "SUSPECTED" else 1, f"the cause is {run.confidence.level}, not proven")
    if run.bundle and not run.bundle.catalog:
        add(1, "no service catalog, so it is not known who is affected")
    actions = [c.action for c in plan.candidates]
    changes_nothing = plan.main.action.action in NOTHING_CHANGES
    status = plan.rehearsal.status
    if status == "not_possible":
        if not changes_nothing:
            add(1, "the change could not be rehearsed")
    elif status != "passed":
        add(3, "the change did not pass the rehearsal")
    critical = {norm(b["component"]) for b in business_impact(run) if b["critical"]}
    names = [c.component for c in impact.components if norm(c.component) in critical]
    if names:
        add(1, f"it reaches critical or customer-facing components: {', '.join(names)}")
    if any(a.change_type == "permission" for a in actions):
        add(1, "it changes who can reach the data")
    if any(a.made_by != "our team" for a in actions):
        add(1, "it depends on someone outside the team")
    if any(a.action == "adapt_input" for a in actions):
        add(1, "it adds a new step instead of going back to a known version")
    if len(actions) > 1:
        add(1, f"{len(actions)} changes are needed together")
    later = _later_changes(run, plan)
    if later:
        add(1, f"the same component changed again afterwards: {', '.join(later)}")
    if _flagged_sources(run, plan):
        add(1, "the evidence for this change contains text that tried to instruct the agent")
    if not factors:
        factors.append("proven cause, rehearsed change, nothing critical affected")
    return factors, "LOW" if points <= 1 else "MEDIUM" if points <= 3 else "HIGH"


def _later_changes(run: Run, plan: Plan) -> list[str]:
    assert run.bundle
    out = []
    for c in plan.candidates:
        s = c.facts.suspect
        same = {norm(s.component)}
        out += [x.id for x in run.bundle.changes if x.id != s.id and x.ts and s.ts and x.ts > s.ts and norm(x.component) in same]
    return list(dict.fromkeys(out))


def _flagged_sources(run: Run, plan: Plan) -> bool:
    assert run.gw
    used = {e.split("#")[0] for c in plan.candidates for e in c.action.evidence_ids}
    return any(f.evidence_id.split("#")[0] in used for f in run.gw.flags)


def _risks(run: Run, plan: Plan, rehearsal_id: str | None) -> list[Risk]:
    out = []
    for c in plan.candidates:
        out += [Risk(risk=risk, mitigation=do, evidence_ids=c.action.evidence_ids[:1]) for risk, do in c.option.risks]
    for cid in _later_changes(run, plan):
        change = next(x for x in run.bundle.changes if x.id == cid)  # type: ignore[union-attr]
        out.append(
            Risk(
                risk=f"{cid} changed the same component afterwards (“{change.summary}”), so the two may clash.",
                mitigation="Read both changes together before applying this one.",
                evidence_ids=[change.evidence_id],
            )
        )
    done = {c.facts.suspect.id for c in plan.candidates}
    for x in run.replay.per_suspect if run.replay.faithful else []:
        if x.suspect_id not in done and _share(x) >= MATERIAL:
            out.append(
                Risk(
                    risk=f"{x.suspect_id} is not fixed by this. On its own it causes {_share(x):.0%} of the damage.",
                    mitigation="Follow it up separately. It is not needed to end this incident.",
                    evidence_ids=[run.replay.evidence_id] if run.replay.evidence_id else [],
                )
            )
    if rehearsal_id:
        out.append(
            Risk(
                risk="The rehearsal ran on the pipeline code and data in the evidence, not on the live system.",
                mitigation="Try the change on a test environment or the smallest live part first.",
                evidence_ids=[rehearsal_id],
            )
        )
    if run.det and run.det.onset:
        out.append(
            Risk(
                risk=f"Numbers published since {iso(run.det.onset)} stay wrong until they are recalculated.",
                mitigation="Recalculate in the order given under impact, and tell the readers which period was wrong.",
                evidence_ids=run.det.evidence[:1],
            )
        )
    return list({r.risk: r for r in out}.values())


def normal_range(run: Run) -> tuple[float, float] | None:
    """The values that would not raise this incident again: the detector's own baseline and threshold."""
    bl = run.det.baseline if run.det else None
    if not bl or bl.get("median") is None or bl.get("scale") is None:
        return None
    spread = run.opts.config.detect.robust_z_threshold * float(bl["scale"])  # type: ignore[arg-type]
    return float(bl["median"]) - spread, float(bl["median"]) + spread  # type: ignore[arg-type]


def _goal(run: Run, plan: Plan) -> str | None:
    """What the metric has to do after the fix. It never asks for more than the rehearsal showed this fix can give."""
    sig, r = run.bundle.signal if run.bundle else None, plan.rehearsal
    drop = ((run.det.deviation if run.det else None) or -1) < 0
    side = "at least" if drop else "at most"
    limit = sig.threshold if sig else None
    band = normal_range(run)
    edge = (band[0] if drop else band[1]) if band else None
    median = sum(band) / 2 if band else None
    usual = f"{edge:.4g} (usually {median:.4g})" if edge is not None else ""
    if edge is None and limit is None:
        return None
    if r.status == "passed" and r.after is not None and edge is not None and (r.after < edge if drop else r.after > edge):
        noise = (edge - median) if median is not None else 0.0  # what the figure moves by on ordinary days
        reach = limit if limit is not None and r.clears_alert else r.after + noise
        rest = [
            x.suspect_id
            for x in run.replay.per_suspect
            if _share(x) >= MATERIAL and x.suspect_id not in {c.facts.suspect.id for c in plan.candidates}
        ]
        gap = f", because of what is left: {', '.join(rest)}" if rest else ""
        return f"{side.capitalize()} {reach:.4g} three times in a row. The rehearsal gave {r.after:.4g}. Expect it to stay a little short of the normal range, which starts at {usual}{gap}"
    if edge is None:
        goal = f"{side.capitalize()} {limit:g}, the alert threshold, three times in a row"
    else:
        goal = f"{side.capitalize()} {edge:.4g}, where the normal range for this hour starts (usually {median:.4g}), three times in a row"
        if limit is not None and (limit > edge if drop else limit < edge):
            goal += f", and past the alert threshold of {limit:g}"
    return goal + (f". The rehearsal gave {r.after:.4g}" if r.after is not None else "")


def _validation(run: Run, leader: Suspect, plan: Plan, out: RehearsalOut) -> list[ValidationCheck]:
    det, sig = run.det, run.bundle.signal if run.bundle else None
    assert det
    checks: list[ValidationCheck] = []

    def add(when: str, check: str, pass_if: str, ids: list[str] | None = None) -> None:
        checks.append(ValidationCheck(when=when, check=check, pass_if=pass_if, evidence_ids=[i for i in ids or [] if i]))  # type: ignore[arg-type]

    for a in (c.action for c in plan.candidates):
        if a.patch:
            add(
                "before the change",
                f"Run git apply --check on the patch for {a.repository_path}",
                "It applies cleanly",
                a.evidence_ids[:2],
            )
        elif a.current_value is not None:
            add(
                "before the change", f"Read the live value on {a.component}", f"It is still {a.current_value}", a.evidence_ids[:1]
            )
    if out.status == "not_possible":
        add(
            "before the change",
            "Try the change on a test environment or on the smallest part first",
            "The checks below pass there",
        )
    goal = _goal(run, plan)
    series = det.series.label() if det.series else None
    if goal:
        ids = det.evidence[:2] if series else [sig.evidence_id] if sig else []
        add("after the change", f"Watch {series or (sig and (sig.metric or sig.name))}", goal, ids)
    jobs = {j: n for c in plan.candidates for j, n in c.facts.failed_jobs.items()}
    if jobs:
        ids = [e for c in plan.candidates for e in c.facts.failed_evidence]
        add(
            "after the change",
            f"Run {', '.join(sorted(jobs)[:3])}",
            "The next three runs succeed and load the usual number of rows",
            ids,
        )
    elif sig and sig.kind == "job_failure":
        add("after the change", f"Run {sig.component or sig.name}", "The next three runs succeed", [sig.evidence_id])
    output = leader.checks.get("output")
    if output and output.result == "for" and leader.source != "data_shift":
        add(
            "after the change",
            f"Check the output of {leader.component}",
            "The series that changed is back in its normal range",
            output.evidence[:2],
        )
    control = leader.checks.get("control")
    if control and control.result == "for":
        add(
            "after the change",
            "Check the parts that were healthy all along",
            "They stay in their normal range",
            control.evidence[-2:],
        )
    if leader.loudness:
        add(
            "after the change",
            f"Count the error lines from {leader.component}",
            "They stop, or fall back to the usual few",
            leader.extra_evidence[:1],
        )
    for text in dict.fromkeys(t for c in plan.candidates for t in c.option.checks):
        add("after the change", text, "Confirmed by the person making the change")
    add(
        "for the next day",
        f"Compare {series or 'the alert'} with the same hours of earlier days",
        "No new alert, and no other component turns abnormal",
    )
    return checks


def _rollback(run: Run, plan: Plan) -> Rollback:
    r = plan.rehearsal
    if plan.main.action.action in NOTHING_CHANGES:
        return Rollback(
            needed=False,
            roll_back_if=[],
            steps=[s for c in plan.candidates for s in c.rollback_steps if c.action.action != "escalate"],
            returns_to="Nothing on our side changes, so there is nothing to undo.",
            limits="",
        )
    patches = [c.rollback_patch for c in plan.candidates if c.rollback_patch]
    steps = ["Before the change, keep a copy of every table that will be recalculated"]
    steps += [s for c in plan.candidates for s in c.rollback_steps]
    steps.append("Put the copies back if the recalculated tables are wrong")
    back = (
        f"The state at the time of the alert, with the metric at about {r.before:.4g}. That is still the incident"
        if r.before is not None
        else "The state at the time of the alert, which is still the incident"
    )
    return Rollback(
        needed=True,
        roll_back_if=[
            "The metric does not pass the check above after two scheduled runs",
            "A part that was healthy turns abnormal",
            "A job that used to succeed starts to fail",
        ],
        steps=steps,
        patch="".join(patches) or None,
        returns_to=f"{back}, so go back to the investigation after a rollback.",
        limits="Reports already sent with recalculated numbers can't be recalled; tell their readers.",
    )


def _ways_to_confirm(run: Run, s: Suspect) -> list[Cited]:
    out = []
    if run.tied:
        text = f"Rule out {run.tied.id} (“{run.tied.summary[:120]}”). It fits the evidence just as well as {s.id}."
        out.append(Cited(text=text, evidence_ids=run.tied.evidence[:1]))
    out += [
        Cited(
            text=f"Undo {s.id} on a test environment, or on the smallest live part, and see if the metric recovers.",
            evidence_ids=s.evidence[:1],
        )
    ]
    for name, c in s.checks.items():
        if c.result == "unknown" and c.detail:
            out.append(Cited(text=f"Find data for the {name} check on {s.id}: {c.detail}.", evidence_ids=s.evidence[:1]))
    return out


# --- when no change is proposed -------------------------------------------------------------------------------


def _without_change(
    run: Run, decision: str, headline: str, why: list[Cited], steps: list[Cited], impact: Impact, risks: list[Risk]
) -> Recommendation:
    return Recommendation(
        decision=decision,  # type: ignore[arg-type]
        headline=headline,
        conditions=[],
        justification=why,
        actions=[],
        rehearsal=RehearsalOut(
            status="not_possible", reason="no change is proposed", threshold=run.opts.config.confidence.replay_threshold
        ),
        alternatives=[],
        risk_level=RiskLevel(level="NONE", factors=["no change is proposed"]),
        risks=risks,
        impact=impact,
        validation=[],
        rollback=Rollback(
            needed=False, roll_back_if=[], steps=[], returns_to="No change is proposed, so there is nothing to undo.", limits=""
        ),
        next_steps=steps,
    )


def _no_change(run: Run) -> Recommendation:
    det = run.det
    assert det and run.bundle
    sig = run.bundle.signal
    steps = [Cited(text="Close the alert as a false alarm, and keep this report with it.", evidence_ids=det.evidence[:1])]
    if sig and sig.threshold is not None:
        steps.append(
            Cited(
                text=f"The fixed threshold of {sig.threshold:g} ignores what is normal for the day and hour, or planned work. Ask the alert's owner to take that into account.",
                evidence_ids=det.evidence[:2],
            )
        )
    nothing = Impact(
        summary="Nothing is broken.",
        components=[],
        recalculate_from_utc=None,
        recalculate_in_order=[],
        failed_runs_to_repeat={},
        if_nothing_is_done="Nothing: the values are explained.",
        evidence_ids=det.evidence[:2],
    )
    risk = Risk(
        risk="A real fault could hide behind an expected dip.",
        mitigation="Look again if the value is still low when the usual dip or the planned work is over.",
        evidence_ids=det.evidence[:1],
    )
    return _without_change(
        run,
        "no_change",
        "The signal is a false alarm, so there is nothing to fix.",
        [Cited(text=det.reason, evidence_ids=det.evidence)],
        steps,
        nothing,
        [risk],
    )


def _investigate_more(run: Run) -> Recommendation:
    det = run.det
    steps = [Cited(text=f"Get the missing {m['item']}. {m['impact']}") for m in run.missing() if m["item"] != "budget"]
    for s in run.ranked()[:3]:
        if not s.against():
            steps.append(
                Cited(text=f"Check {s.id} by hand (“{s.summary[:120]}”). It is not ruled out.", evidence_ids=s.evidence[:1])
            )
    owner = owner_of(run, det.symptom and run.graph.display(det.signal_node)) if det else None
    if owner:
        steps.append(
            Cited(
                text=f"Tell {owner}, who own the component that raised the alert, that the cause is still open.",
                evidence_ids=det.evidence[:1],
            )
        )  # type: ignore[union-attr]
    why = [Cited(text=run.confidence.rule, evidence_ids=(det.evidence[:2] if det else []))]
    impact = (
        _impact(run, None)
        if det and run.bundle
        else Impact(
            summary="Unknown: the evidence could not be read.",
            components=[],
            recalculate_from_utc=None,
            recalculate_in_order=[],
            failed_runs_to_repeat={},
            if_nothing_is_done="Unknown.",
            evidence_ids=[],
        )
    )
    risk = Risk(
        risk="A change made now would be a guess, and could hide the real fault or add a second one.",
        mitigation="Collect the evidence below first, then run Alibi again.",
    )
    headline = "The evidence does not show a cause yet, so make no change until what is missing has been collected."
    return _without_change(run, "investigate_more", headline, why, steps, impact, [risk])


def summary_for_trace(rec: Recommendation) -> dict[str, Any]:
    return {
        "decision": rec.decision,
        "actions": [a.title for a in rec.actions] or None,
        "rehearsal": rec.rehearsal.status,
        "recovery": rec.rehearsal.recovery,
        "risk": rec.risk_level.level,
        "alternatives": len(rec.alternatives),
    }

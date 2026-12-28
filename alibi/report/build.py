"""Turn a finished Run into the Package, then write package.json, report.html, trace.jsonl and the proposed patches."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from alibi.agent import Run
from alibi.diagnose.severity import assess_severity
from alibi.investigate.suspects import Suspect
from alibi.report.html import render_html
from alibi.report.package import (
    ChainStepOut,
    CheckOut,
    EvidenceOut,
    Package,
    ReplayOut,
    ReplaySuspectOut,
    RootCauseOut,
    SuspectOut,
    TimelineOut,
)
from alibi.report.short import in_short
from alibi.timeutil import iso

MODE_NOTES = {
    "full": "Full Alibi: LLM hypotheses and prose, code checks, replay.",
    "model_when_needed": "Checks, replay and confidence are code. A language model is asked only when they end without a named "
    "cause, and it can only point at lines of the evidence.",
    "no_replay": "Alibi without replay (comparison mode): replay was deliberately not run.",
    "reduced_no_llm": "REDUCED MODE (--no-llm): no language model was used. Hypotheses and prose are templated by code. "
    "Detection, checks, replay and confidence rules are unchanged.",
    "reduced_no_llm_no_replay": "REDUCED MODE (--no-llm) and replay disabled (comparison mode).",
}
MAX_TIMELINE = 200
MINOR_SHARE = 0.02  # a replayed suspect explaining at least this share of the symptom is reported as a contributor
_BREAKS = re.compile(r"[\s\x00-\x1f\x7f-\x9f]+")


def _one_line(text: str) -> str:
    """Bundle-derived text in a headline or a patch note may not start a line of its own."""
    return _BREAKS.sub(" ", text).strip()


def _when_needed_note(run: Run) -> str:
    if run.opts.mode != "model_when_needed":
        return ""
    if run.model_unasked:
        return " It was needed for this incident, but no line of evidence could be put to it."
    if run.llm is None or not run.llm.calls + run.llm.failures:
        return " It was not needed for this incident."
    held = "its answer passed the checks" if run.model_lead else "it gave no answer that passed the checks"
    return f" It was asked for this incident, and {held}."


def build_package(run: Run) -> Package:
    assert run.recommendation is not None, "execute() always ends with a recommendation"
    det, bundle, gw = run.det, run.bundle, run.gw
    sig = bundle.signal if bundle else None
    _assign_statuses(run)
    suspects = [_suspect_out(s) for s in run.ranked()]
    root = None
    if run.leader is not None and run.diagnosis is not None:
        d = run.diagnosis
        root = RootCauseOut(
            suspect_id=run.leader.id,
            kind=run.leader.kind,
            component=run.leader.component,
            summary=run.leader.summary,
            what=d.what,
            where=d.where,
            why=d.why,
            evidence_ids=list(dict.fromkeys(d.root_cause_evidence_ids or run.leader.evidence)),
        )
    chain = [
        ChainStepOut(text=s.text, evidence_ids=s.evidence_ids) for s in (run.diagnosis.causal_chain if run.diagnosis else [])
    ]
    timeline = _timeline(run)
    replay = _replay_out(run)
    severity = assess_severity(run)
    cited = _cited_ids(run, suspects, chain, timeline, root)
    cited += [
        e
        for e in [
            *severity["evidence_ids"],
            *(run.det.grouped_alerts if run.det else []),
            *(run.det.duplicate_alerts if run.det else []),
            *_recommendation_ids(run.recommendation),
            *(e for a in (run.review_request.answers if run.review_request else []) for e in a.evidence_ids),
        ]
        if e not in cited
    ]
    evidence = _evidence(run, cited)
    domain = _domain(run)
    pkg = Package(
        incident={
            "id": f"{bundle.name if bundle else run.source.name}",
            "bundle": run.source.name,
            "signal": {
                "kind": sig.kind if sig else None,
                "name": sig.name if sig else None,
                "component": sig.component if sig else None,
                "metric": sig.metric if sig else None,
                "segment": sig.segment if sig else None,
                "value": sig.value if sig else None,
                "threshold": sig.threshold if sig else None,
                "observed_at_utc": iso(sig.observed_at) if sig else None,
                "observed_at_original": sig.observed_at_raw if sig else None,
                "evidence_id": sig.evidence_id if sig else None,
            },
            "generated_at_utc": iso(datetime.now(UTC)),
        },
        mode=run.opts.mode,  # type: ignore[arg-type]
        mode_note=MODE_NOTES[run.opts.mode] + _when_needed_note(run) + _fallback_note(run),
        in_short=in_short(run),
        verdict=det.verdict if det else "insufficient_data",  # type: ignore[arg-type]
        verdict_reason=det.reason if det else (run.stop_reason or "bundle could not be analysed"),
        verdict_evidence=det.evidence if det else [],
        domain=domain,
        severity=severity,
        first_affected_component=_first_affected(run),
        symptom={
            "text": det.symptom if det else "",
            "series": det.series.label() if det and det.series else None,
            "onset_utc": iso(det.onset) if det else None,
            "baseline": det.baseline if det else None,
            "relative_deviation": round(det.deviation, 4) if det and det.deviation is not None else None,
        },
        root_cause=root,
        causal_chain=chain,
        confidence={
            "level": run.confidence.level,
            "rule": run.confidence.rule,
            "replay_threshold": run.opts.config.confidence.replay_threshold,
            "set_by": "code (alibi/diagnose/confidence.py); the LLM cannot set it",
            "joint_with": run.joint,
        },
        contributors=[
            {"suspect_id": s.id, "summary": s.summary, "reason": s.reason} for s in run.suspects if s.status == "contributor"
        ],
        rejected_suspects=[
            {"suspect_id": s.id, "summary": s.summary, "reason": s.reason, "evidence_ids": s.all_evidence()[:4]}
            for s in run.ranked()
            if s.status == "rejected"
        ],
        suspects=suspects,
        hypotheses=run.hypotheses,
        replay=replay,
        missing_evidence=run.missing(),
        flagged_text=[
            {
                "evidence_id": f.evidence_id,
                "rule": f.rule,
                "excerpt": f.excerpt[:200],
                "effect": "none: bundle text cannot change tools, budget, confidence rules or output path",
            }
            for f in (gw.flags if gw else [])
        ],
        removed_claims=run.removed_claims,
        timeline=timeline,
        blast_radius=run.blast_radius(),
        dependencies=run.dependencies(),
        alerts={
            "grouped": det.grouped_alerts if det else [],
            "duplicates": det.duplicate_alerts if det else [],
            "unrelated": det.unrelated_alerts if det else [],
        },
        assumptions=run.assumptions(),
        loops=run.loops,
        evidence=evidence,
        budget={
            "wall_clock_limit_s": run.budget.wall_limit,
            "hard_ceiling_s": run.opts.config.budget.hard_ceiling_seconds,
            "max_tool_calls": run.opts.config.budget.max_tool_calls,
            "max_tokens": run.opts.config.budget.max_tokens,
            "max_loops": run.opts.config.budget.max_investigation_loops,
            "exhausted": run.budget.exhausted,
            "stopped_early": run.stop_reason,
        },
        usage={
            "mode": run.opts.mode,
            "provider": run.opts.provider.name if run.opts.provider else "none",
            "model": run.opts.provider.model if run.opts.provider else None,
            "tokens_in": run.budget.tokens_in,
            "tokens_out": run.budget.tokens_out,
            "llm_calls": run.llm.calls if run.llm else 0,
            "llm_failed_asks": run.llm.failures if run.llm else 0,  # fell back to code-only output for that step
            "llm_truncated_replies": run.llm.truncated if run.llm else 0,
            "reasoning_tokens": run.llm.reasoning_tokens if run.llm else 0,
            "quota_exhausted": run.llm.quota_exhausted if run.llm else False,
            "tool_calls": run.budget.tool_calls,
            "sandbox_runs": run.replay.runs + run.rehearsal_runs,
            "wall_seconds": round(run.elapsed(), 3),
            **run.compute_usage(),
        },
        reproducibility=run.reproducibility(),
        bundle_notes={
            "files": [{"path": f.path, "kind": f.kind, "reason": f.reason} for f in (bundle.files if bundle else [])],
            "problems": bundle.problems if bundle else [],
            "assumed_utc_sources": bundle.assumed_utc_sources if bundle else [],
            "masked": gw.masker.stats() if gw else {},
        },
        recommendation=run.recommendation.model_copy(update={"headline": _one_line(run.recommendation.headline)}),
        review_request=run.review_request,
    )
    return pkg


def _assign_statuses(run: Run) -> None:
    by_rep = {r.suspect_id: r for r in run.replay.per_suspect}
    leader = run.leader.id if run.leader else None
    effects = {n for n, _ in run.graph.downstream(run.leader.node)} if run.leader and run.leader.node else set()
    for s in run.suspects:
        rep = by_rep.get(s.id) if run.replay.faithful else None
        if s.id == leader:
            s.status, s.reason = "root_cause", run.confidence.rule
            continue
        if s.id in run.joint:
            s.status, s.reason = "contributor", "jointly proven with the root cause by pair replay"
            continue
        if rep is not None and max(rep.undo_recovery, rep.inject_recreation) >= MINOR_SHARE and leader:
            s.status = "contributor"
            s.reason = (
                f"real but minor: undo recovers {rep.undo_recovery:.0%} and inject recreates "
                f"{rep.inject_recreation:.0%} of the symptom"
            )
            if s.loudness:
                s.reason += f"; its {s.loudness} error lines are real but explain little of the symptom"
            continue
        if s.source == "data_shift" and run.leader and run.leader.node and s.node in effects:
            s.status, s.reason = "rejected", f"this output shift is an effect of the root cause {leader}, which is upstream of it"
            continue
        if rep is not None:
            s.status = "rejected"
            s.reason = f"has an alibi: undo recovers {rep.undo_recovery:.0%}, inject recreates {rep.inject_recreation:.0%} of the symptom"
            continue
        against = s.against()
        if against:
            order = ["timing", "lineage", "control", "output"]
            k = next(x for x in order + against if x in against)
            s.status, s.reason = "rejected", f"{k}: {s.checks[k].detail}"
            if s.loudness:
                s.reason += f" ({s.loudness} error lines: real, but not the cause)"
        elif leader:
            s.status, s.reason = (
                "rejected",
                f"weaker evidence than {leader} (score {s.score:g} vs {run.leader.score:g}); not ruled out",
            )
        else:
            s.status, s.reason = "open", "not ruled out; evidence insufficient to decide"


def _suspect_out(s: Suspect) -> SuspectOut:
    return SuspectOut(
        id=s.id,
        kind=s.kind,
        source=s.source,
        component=s.component,
        ts_utc=iso(s.ts),
        ts_original=s.ts_raw,
        summary=s.summary[:500],
        playbook=s.playbook or "generic",
        checks={k: CheckOut(result=c.result, detail=c.detail, evidence_ids=c.evidence) for k, c in s.checks.items()},  # type: ignore[arg-type]
        score=s.score,
        loudness=s.loudness,
        status=s.status,
        reason=s.reason,
        evidence_ids=s.all_evidence()[:8],  # type: ignore[arg-type]
    )


def _timeline(run: Run) -> list[TimelineOut]:
    entries = run.timeline
    if len(entries) > MAX_TIMELINE:
        keep = [e for e in entries if not e.kind.startswith("log:")]
        logs = [e for e in entries if e.kind.startswith("log:")]
        onset = run.det.onset if run.det else None
        if onset:
            logs.sort(key=lambda e: abs((e.ts - onset).total_seconds()))
        entries = sorted(keep + logs[: max(0, MAX_TIMELINE - len(keep))], key=lambda e: e.ts)[-MAX_TIMELINE:]
    return [
        TimelineOut(
            ts_utc=iso(e.ts),
            ts_original=e.ts_raw,
            source=e.source,
            kind=e.kind,
            component=e.component,
            text=e.text,
            evidence_id=e.evidence_id,
        )
        for e in entries
    ]


def _replay_out(run: Run) -> ReplayOut | None:
    r = run.replay
    return ReplayOut(
        status=r.status,
        detail=r.detail,
        threshold=run.opts.config.confidence.replay_threshold,
        broken_value=r.broken_value,
        healthy_value=r.healthy_value,
        observed_value=r.observed_value,
        faithful=r.faithful,
        per_suspect=[ReplaySuspectOut(**vars(x)) for x in r.per_suspect],
        pairs=r.pairs,
        not_replayable=r.not_replayable,
        unmatched_manifest_entries=r.unmatched,
        sandbox_runs=r.runs,
    )


def _cited_ids(
    run: Run, suspects: list[SuspectOut], chain: list[ChainStepOut], timeline: list[TimelineOut], root: RootCauseOut | None
) -> list[str]:
    ids: list[str] = list(run.det.evidence if run.det else [])
    if root:
        ids += root.evidence_ids
    for c in chain:
        ids += c.evidence_ids
    for s in suspects:
        ids += s.evidence_ids
        for c in s.checks.values():
            ids += c.evidence_ids
    ids += [t.evidence_id for t in timeline]
    if run.gw:
        ids += [f.evidence_id for f in run.gw.flags]
    if run.replay.evidence_id:
        ids.append(run.replay.evidence_id)
    return list(dict.fromkeys(i for i in ids if i))


def _recommendation_ids(node: Any) -> list[str]:
    """Every evidence ID cited anywhere in the recommendation."""
    if isinstance(node, BaseModel):
        node = node.model_dump()
    if isinstance(node, dict):
        own = [node["evidence_id"]] if isinstance(node.get("evidence_id"), str) else []
        return own + list(node.get("evidence_ids") or []) + [i for v in node.values() for i in _recommendation_ids(v)]
    return [i for v in node for i in _recommendation_ids(v)] if isinstance(node, list) else []


def _evidence(run: Run, ids: list[str]) -> list[EvidenceOut]:
    if run.gw is None:
        return []
    out = []
    for eid in ids:
        item = run.gw.store.resolve(eid)
        if item is None:
            continue
        ctx = run.gw.store.context(eid)
        out.append(
            EvidenceOut(
                id=eid,
                source=item.source,
                kind=item.kind,
                text=item.text[:2000],
                line_start=item.line_start,
                line_end=item.line_end,
                context_start=ctx[0] if ctx else None,
                context=[ln[:400] for ln in ctx[1]] if ctx else [],
                derived_from=list(item.derived_from),
            )
        )
    return out


def _domain(run: Run) -> dict[str, str]:
    pb = run.playbooks
    if pb is None:
        return {"id": "generic", "name": "unclassified", "basis": "playbooks not loaded"}
    if run.leader is not None:
        b = pb.get(run.leader.playbook)
        return {"id": b.id, "name": b.name, "basis": f"class of the root cause {run.leader.id}"}
    top = run.ranked()[:1]
    if top and run.det and run.det.verdict == "incident":
        b = pb.get(top[0].playbook)
        return {
            "id": b.id,
            "name": b.name,
            "basis": f"tentative: class of the highest-ranked suspect {top[0].id}; no root cause named",
        }
    return {"id": pb.fallback.id, "name": pb.fallback.name, "basis": "no root cause; not classified"}


def _first_affected(run: Run) -> dict[str, str | None]:
    if run.leader is not None and run.confidence.level in ("PROVEN", "SUPPORTED", "SUSPECTED"):
        return {"name": run.leader.component, "basis": f"component of the root cause ({run.confidence.level})"}
    shifts = [s for s in run.suspects if s.source in ("data_shift", "run_failures") and s.ts]
    if shifts:
        first = min(shifts, key=lambda s: s.ts)
        return {"name": first.component, "basis": "earliest abnormal component upstream of the symptom (no root cause named)"}
    node = run.det.signal_node if run.det else None
    if run.graph.empty:
        return {"name": node, "basis": "alerting component; no lineage, so upstream components could not be examined"}
    return {"name": run.graph.display(node) if node else None, "basis": "alerting component; nothing upstream was found abnormal"}


def write_outputs(run: Run, out_dir: Path) -> Package:
    pkg = build_package(run)
    out_dir.mkdir(parents=True, exist_ok=True)
    data = pkg.model_dump(mode="json")
    (out_dir / "package.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (out_dir / "report.html").write_text(
        render_html(json.loads((out_dir / "package.json").read_text(encoding="utf-8"))), encoding="utf-8"
    )
    patches = _write_patches(pkg, out_dir)
    run.trace.step(
        "report", "written", "package.json validated; report.html rendered from it", out=str(out_dir.name), patches=patches
    )
    run.trace.write(out_dir / "trace.jsonl")
    return pkg


def _write_patches(pkg: Package, out_dir: Path) -> list[str]:
    """The proposed diffs as separate files, for the person who makes the change. Git skips the lines above a diff."""
    rec = pkg.recommendation
    forward = "".join(a.patch for a in rec.actions if a.patch)
    names = []
    for name, text in (("proposed_fix.patch", forward), ("rollback.patch", rec.rollback.patch or "")):
        path = out_dir / name
        path.unlink(missing_ok=True)  # an earlier run may have proposed something else
        if text:
            note = (
                f"PROPOSED, NOT APPLIED. {_one_line(rec.headline)}\n"
                f"Needs a person's approval. Written by Alibi for {_one_line(str(pkg.incident['id']))}.\n\n"
            )
            path.write_text(note + text, encoding="utf-8")
            names.append(name)
    return names


def _fallback_note(run: Any) -> str:
    if run.llm is None or not run.llm.failures:
        return ""
    return (
        f" WARNING: {run.llm.failures} model step(s) failed and used the code-only (reduced-mode) output instead;"
        " see llm_error / llm_gave_up in trace.jsonl."
    )

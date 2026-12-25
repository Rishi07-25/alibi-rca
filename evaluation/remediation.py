"""Score the Level 2 recommendation against an answer key.

The key says, for each injected fault, what a sensible engineer would do. It was written on 2026-12-25, before the
recommendation stage was run on any held-out set, and it is never shown to the agent.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from alibi.report.package import Package


@dataclass(frozen=True)
class Expected:
    actions: tuple[str, ...]  # any of these is right
    decision: tuple[str, ...] = ("make_change", "confirm_first")
    file: str | None = None  # the end of the path that has to be changed, when a patch is due
    value: str | None = None  # the value that has to come back


KEY = {
    "tz_drop": Expected(("revert_change",), file="timeparse.py"),
    "sql_grace_sign": Expected(("revert_change",), file="sql/kpi.sql"),
    "sql_interval_unit": Expected(("revert_change",), file="sql/kpi.sql"),
    "sql_extra_filter": Expected(("revert_change",), file="sql/parse.sql"),
    "config_window": Expected(("restore_value",), file="config/pipeline.yaml", value="60"),
    "config_grace": Expected(("restore_value",), file="config/pipeline.yaml", value="30"),
    "infra_oom": Expected(("restore_value",), value="4Gi"),
    # The data arrives in a new format. Reading the new format, or getting the old one back, are both right.
    "schema_enum": Expected(("adapt_input", "reverse_recorded_change")),
    "schema_ts_format": Expected(("adapt_input", "reverse_recorded_change")),
    "schema_codes_padded": Expected(("adapt_input", "reverse_recorded_change")),
    "schema_ts_epoch": Expected(("adapt_input", "reverse_recorded_change")),
    # Codes were replaced by numbers. No mapping is in the evidence, so inventing one would be wrong.
    "schema_codes_numeric": Expected(("reverse_recorded_change",)),
    "api_throttle_major": Expected(("reduce_load", "wait_for_provider"), ("make_change", "confirm_first", "wait")),
    "dq_null_ts": Expected(("correct_data",)),
    "dq_mislabel": Expected(("correct_data",)),
    "pipeline_partial": Expected(("reverse_recorded_change",)),
    "pipeline_skip": Expected(("reverse_recorded_change",)),
    "gcp_degraded": Expected(("wait_for_provider",), ("wait", "confirm_first")),
    "auth_iam": Expected(("restore_access",)),
    "auth_key_rotation": Expected(("update_credential",)),
    "promise_rule": Expected(("reverse_recorded_change",)),
}
# Ids and thresholds here are the scorer's own. The agent has no access to them.
RECOVERED = 0.80  # share of the damage undone, against the healthy value that the simulator measured


def score_recommendation(truth: dict[str, Any], pkg: Package) -> dict[str, Any]:
    """Each check is True, False or None (does not apply). ``ok`` needs every one that applies."""
    rec = pkg.recommendation
    out: dict[str, Any] = {
        "incident": truth["incident"],
        "decision": rec.decision,
        "actions": [a.action for a in rec.actions],
        "risk": rec.risk_level.level,
        "rehearsal": rec.rehearsal.status,
    }
    none_due = truth["verdict"] != "incident" or truth.get("expected_level") == "UNKNOWN"
    checks: dict[str, bool | None] = dict.fromkeys(("action", "target", "exact", "recovers", "harmless"))
    checks["complete"] = _complete(pkg)
    if none_due:
        due = "no_change" if truth["verdict"] != "incident" else "investigate_more"
        checks["action"] = rec.decision == due
        checks["harmless"] = not rec.actions
    else:
        faults = [KEY[f] for f in truth["fault_type"].split("+")]
        by_id = {s.id: s for s in pkg.suspects}
        targets = [(a, by_id.get(a.fixes or "")) for a in rec.actions]
        checks["action"] = rec.decision in faults[0].decision and all(
            any(a.action in f.actions for a in rec.actions) for f in faults
        )
        checks["target"] = bool(targets) and all(
            any(_is(c, a.fixes, s.component if s else None) for a, s in targets) for c in truth["causes"]
        )
        exact = [_exact(f, rec.actions) for f in faults if f.file or f.value]
        checks["exact"] = all(exact) if exact else None
        checks["harmless"] = not any(t.rows_made_worse for t in rec.rehearsal.tables) and all(
            any(_is(c, a.fixes, s.component if s else None) for c in truth["causes"]) or _minor(truth, a.fixes)
            for a, s in targets
        )
        after = rec.rehearsal.metric_after
        if truth["replayable"]:
            gap = truth["healthy_value"] - truth["observed_value"]
            checks["recovers"] = after is not None and (after - truth["observed_value"]) / gap >= RECOVERED
    out |= checks
    out["ok"] = all(v for v in checks.values() if v is not None)
    return out


def _is(cause: dict[str, Any], fixes: str | None, component: str | None) -> bool:
    return fixes == cause["id"] if cause.get("id") else component == cause.get("component")


def _minor(truth: dict[str, Any], suspect: str | None) -> bool:
    """An extra fix is fine when the simulator measured that its suspect does move the metric."""
    share = truth.get("measured_shares", {}).get(suspect or "", {})
    return share.get("undo_share", 0.0) > 0.02


def _exact(want: Expected, actions: list[Any]) -> bool:
    for a in actions:
        if a.action not in want.actions:
            continue
        if want.file and not (a.patch and (a.repository_path or "").endswith(want.file)):
            continue
        if want.value and a.proposed_value != want.value:
            continue
        if want.value and want.file and not re.search(rf"^\+.*\b{re.escape(want.value)}\b", a.patch or "", re.M):
            continue
        return True
    return False


def _complete(pkg: Package) -> bool:
    """Everything the problem statement asks for in an approval package is filled in, and nothing is applied."""
    rec = pkg.recommendation
    known = {e.id for e in pkg.evidence}
    cited = [e for j in rec.justification for e in j.evidence_ids]
    always = [
        rec.headline,
        rec.justification,
        rec.risks,
        rec.risk_level.factors,
        rec.impact.summary,
        rec.rollback.returns_to,
        set(cited) <= known,
        pkg.human_gate.state == "awaiting_review",
        pkg.changes_applied is False,
    ]
    if rec.actions:
        always += [
            rec.conditions,
            all(a.steps and a.component for a in rec.actions),
            any(v.when == "after the change" for v in rec.validation),
            rec.rollback.steps,
            rec.impact.components or not any(m["item"] == "lineage" for m in pkg.missing_evidence),
        ]
    else:
        always.append(rec.next_steps)
    return all(bool(x) for x in always)


CHECKS = (
    ("right kind of action", "action"),
    ("aimed at the real cause", "target"),
    ("exact file and value", "exact"),
    ("undoes at least 80% of the damage (simulator's healthy value)", "recovers"),
    ("no row made worse, nothing unneeded changed", "harmless"),
    ("package complete, nothing applied", "complete"),
    ("all of the above", "ok"),
)


def summarise_recommendations(rows: list[dict[str, Any]]) -> dict[str, list[int]]:
    return {key: [sum(1 for r in rows if r[key]), sum(1 for r in rows if r[key] is not None)] for _, key in CHECKS}


def render_recommendations(rows: list[dict[str, Any]]) -> list[str]:
    total = summarise_recommendations(rows)
    lines = ["", "## Recommendation (Level 2)", "", "| check | alibi |", "|---|---|"]
    lines += [f"| {label} | {total[key][0]}/{total[key][1]} |" for label, key in CHECKS]
    lines += ["", "| incident | decision | action | rehearsal | risk | all checks |", "|---|---|---|---|---|---|"]
    for r in rows:
        failed = [k for _, k in CHECKS if r[k] is False and k != "ok"]
        verdict = "yes" if r["ok"] else f"no: {', '.join(failed)}"
        lines.append(
            f"| {r['incident']} | {r['decision']} | {', '.join(r['actions']) or '-'} | {r['rehearsal']} | {r['risk']} | {verdict} |"
        )
    return lines

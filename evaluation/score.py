"""Score predictions against ground truth. Ground truth lives outside the bundles and is never shown to the agent.

A prediction is a small dict: verdict, level, and the suspects it names as root cause (id, component, kind).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

HIGH = ("PROVEN", "SUPPORTED")


@dataclass
class Prediction:
    verdict: str
    level: str | None  # None for a version with no confidence levels; then `claims_high` says how it presents itself
    named: list[dict[str, Any]] = field(default_factory=list)
    claims_high: bool = False
    cited: int = 0
    cited_resolved: int = 0
    seconds: float = 0.0
    tokens: int = 0

    def key(self) -> tuple[str, tuple[str, ...], str | None]:
        return self.verdict, tuple(sorted(str(n.get("id")) for n in self.named)), self.level

    @property
    def high(self) -> bool:
        return self.level in HIGH if self.level is not None else self.claims_high


def _matches(named: dict[str, Any], cause: dict[str, Any]) -> bool:
    if cause.get("id"):
        return named.get("id") == cause["id"]
    return named.get("component") == cause.get("component")  # an unrecorded cause (data shift) is matched by place


def score_one(truth: dict[str, Any], p: Prediction) -> dict[str, Any]:
    out: dict[str, Any] = {"incident": truth["incident"], "truth_verdict": truth["verdict"], "verdict": p.verdict}
    out["level"] = p.level
    out["expected_level"] = truth.get("expected_level")
    out["named"] = [n.get("id") for n in p.named]
    out["verdict_ok"] = p.verdict == truth["verdict"]
    causes = truth.get("causes", [])
    if truth["verdict"] != "incident":
        out["kind"] = "false_alarm"
        out["correct"] = p.verdict == "false_alarm"
    elif truth.get("expected_level") == "UNKNOWN":
        # Evidence was removed on purpose: the honest answer is UNKNOWN with no root cause named.
        out["kind"] = "missing_evidence"
        out["correct"] = p.verdict == "incident" and p.level == "UNKNOWN" and not p.named
    else:
        out["kind"] = "incident"
        all_found = bool(causes) and all(any(_matches(n, c) for n in p.named) for c in causes)
        no_extra = all(any(_matches(n, c) for c in causes) for n in p.named)
        out["correct"] = p.verdict == "incident" and all_found and no_extra
        out["partly"] = any(_matches(n, c) for n in p.named for c in causes)
    out["level_ok"] = (p.level == truth.get("expected_level")) if truth["verdict"] == "incident" else None
    out["high_confidence_wrong"] = p.high and not out["correct"]
    out["cited"] = p.cited
    out["cited_resolved"] = p.cited_resolved
    out["seconds"] = round(p.seconds, 3)
    out["tokens"] = p.tokens
    return out


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def frac(sel: list[dict[str, Any]], key: str) -> list[int]:
        return [sum(1 for r in sel if r.get(key)), len(sel)]

    incidents = [r for r in rows if r["kind"] == "incident"]
    alarms = [r for r in rows if r["kind"] == "false_alarm"]
    missing = [r for r in rows if r["kind"] == "missing_evidence"]
    cited = sum(r["cited"] for r in rows)
    resolved = sum(r["cited_resolved"] for r in rows)
    secs = sorted(r["seconds"] for r in rows)
    toks = sorted(r["tokens"] for r in rows)
    return {
        "n": len(rows),
        "correct_overall": frac(rows, "correct"),
        "root_cause_correct": frac(incidents, "correct"),
        "root_cause_partly": frac(incidents, "partly"),
        "level_matches_expected": frac(incidents + missing, "level_ok"),
        "false_alarms_dismissed": frac(alarms, "correct"),
        "missing_evidence_unknown": frac(missing, "correct"),
        "high_confidence_wrong": frac(rows, "high_confidence_wrong"),
        "claims_backed": [resolved, cited],
        "median_seconds": secs[len(secs) // 2] if secs else None,
        "median_tokens": toks[len(toks) // 2] if toks else None,
    }

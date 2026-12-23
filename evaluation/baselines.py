"""Comparison versions that are not Alibi.

- loudest_error: the naive on-call habit. It takes the same suspect list Alibi extracts and blames the one with
  the most error lines attached. It never dismisses an alert and always answers, so it presents every answer as
  certain. Loudness is the one signal Alibi records but never scores.
- plain_llm: one model with generic read-only tools (list, read, search) over the same masked gateway, and no
  baselines, lineage, replay or confidence rules. It needs a configured model; it has not been run.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from alibi.budget import Budget
from alibi.config import AlibiConfig
from alibi.gateway.adapter import AccessDenied, LocalDirAdapter
from alibi.gateway.gateway import ReadOnlyGateway
from alibi.llm.client import LLMClient
from alibi.llm.provider import Provider
from alibi.llm.schemas import BaselineOut
from alibi.report.package import Package
from alibi.trace import Trace
from evaluation.score import Prediction


def loudest_error(pkg: Package) -> Prediction:
    ranked = sorted(pkg.suspects, key=lambda s: -s.loudness)  # stable: ties keep extraction order
    top = ranked[0] if ranked else None
    named = [{"id": top.id, "component": top.component, "kind": top.kind}] if top else []
    return Prediction("incident", None, named, claims_high=bool(named))


def plain_llm(
    bundle: Path, provider: Provider, cfg: AlibiConfig, max_turns: int = 6, stats: dict[str, Any] | None = None
) -> Prediction:
    pred = _plain_llm(bundle, provider, cfg, max_turns, stats if stats is not None else {})
    return pred


def _plain_llm(bundle: Path, provider: Provider, cfg: AlibiConfig, max_turns: int, stats: dict[str, Any]) -> Prediction:
    started = time.monotonic()
    gw = ReadOnlyGateway(LocalDirAdapter(bundle))
    budget, trace = Budget(cfg.budget), Trace()
    client = LLMClient(provider, cfg.llm, budget, trace)
    files = gw.list_files()
    signal = next((gw.read_text(f) for f in files if "signal" in f.lower() or "alert" in f.lower()), "")[:4000]
    results: list[str] = []
    out: BaselineOut | None = None
    for _ in range(max_turns):
        out = client.ask(
            "baseline.v1",
            BaselineOut,
            "baseline",
            tools="list_files, read(path, start_line, end_line), search(pattern)",
            signal=signal,
            files="\n".join(files[:300]),
            results="\n\n".join(results)[-30000:],
            remaining=str(max(0, cfg.budget.max_tool_calls - budget.tool_calls)),
        )
        if out is None or not out.tool_calls:
            break
        for call in out.tool_calls[:6]:
            budget.charge_tool()
            try:
                if call.tool == "list_files":
                    res: Any = files
                elif call.tool == "read":
                    res = gw.read(str(call.args.get("path", "")), int(call.args.get("start_line", 1)), call.args.get("end_line"))
                elif call.tool == "search":
                    res = gw.search(str(call.args.get("pattern", "")))
                else:
                    res = {"error": "unknown tool"}
            except (AccessDenied, FileNotFoundError, ValueError, TypeError) as exc:
                res = {"error": str(exc)}
            results.append(f"{call.tool} {json.dumps(call.args)[:200]} -> {json.dumps(res, default=str)[:3000]}")
    stats.update(
        llm_calls=client.calls,
        failed_asks=client.failures,
        quota_exhausted=client.quota_exhausted,
        tokens_in=budget.tokens_in,
        tokens_out=budget.tokens_out,
        tool_calls=budget.tool_calls,
    )
    if out is None:
        return Prediction("incident", None, [], seconds=time.monotonic() - started, tokens=budget.tokens_in + budget.tokens_out)
    named = [{"id": out.root_cause_id, "component": None, "kind": None}] if out.root_cause_id else []
    cited = len(out.evidence_ids)
    resolved = sum(1 for e in out.evidence_ids if gw.store.exists(e))
    return Prediction(
        "false_alarm" if out.verdict.strip().lower() == "false_alarm" else "incident",
        None,
        named,
        claims_high=out.confidence == "high",
        cited=cited,
        cited_resolved=resolved,
        seconds=time.monotonic() - started,
        tokens=budget.tokens_in + budget.tokens_out,
    )

"""Read-only tools an LLM may call. The registry is fixed in code; bundle text cannot add or change tools.

Each call is charged to the budget, written to the trace, and returns evidence IDs for what it retrieved.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Any

from alibi.budget import Budget
from alibi.bundle.records import Bundle
from alibi.detect.stats import MetricIndex
from alibi.gateway import AccessDenied, ReadOnlyGateway
from alibi.investigate.lineage import norm
from alibi.timeutil import iso, parse_ts
from alibi.trace import Trace

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass
class ToolContext:
    gw: ReadOnlyGateway
    bundle: Bundle
    index: MetricIndex
    budget: Budget
    trace: Trace


def _list_files(ctx: ToolContext, **_: Any) -> dict[str, Any]:
    return {"files": ctx.gw.list_files()[:300], "evidence_ids": []}


def _read_file(ctx: ToolContext, path: str = "", start_line: int = 1, end_line: int | None = None, **_: Any) -> dict[str, Any]:
    r = ctx.gw.read(str(path), int(start_line or 1), int(end_line) if end_line else None)
    return {"text": r["text"], "evidence_ids": [r["evidence_id"]] if r["evidence_id"] else []}


def _search(ctx: ToolContext, pattern: str = "", path_glob: str | None = None, **_: Any) -> dict[str, Any]:
    hits = ctx.gw.search(str(pattern), path_glob, max_hits=25)
    return {"hits": hits, "evidence_ids": [h["evidence_id"] for h in hits]}


def _query_metrics(
    ctx: ToolContext,
    metric: str | None = None,
    component: str | None = None,
    segment: str | None = None,
    start: str | None = None,
    end: str | None = None,
    **_: Any,
) -> dict[str, Any]:
    lo, _ = parse_ts(start) if start else (None, False)
    hi, _ = parse_ts(end) if end else (None, False)
    out = []
    for key in ctx.index.find(metric, component, segment)[:6]:
        pts = [p for p in ctx.index.series(key) if (lo is None or p.ts >= lo) and (hi is None or p.ts <= hi)][-24:]
        out.append({"series": key.label(), "points": [[iso(p.ts), p.value, p.evidence_id] for p in pts]})
    return {"series": out, "evidence_ids": [pt[2] for s in out for pt in s["points"][-3:]]}


def _query_runs(ctx: ToolContext, job: str | None = None, status: str | None = None, **_: Any) -> dict[str, Any]:
    rows = [r for r in ctx.bundle.runs if (not job or norm(job) in norm(r.job)) and (not status or status.lower() in r.status)]
    rows = sorted(rows, key=lambda r: r.started_at or _EPOCH)[-30:]
    data = [
        {"job": r.job, "started_at": iso(r.started_at), "status": r.status, "error": r.error[:200], "id": r.evidence_id}
        for r in rows
    ]
    return {"runs": data, "evidence_ids": [r["id"] for r in data]}


TOOLS: MappingProxyType[str, Callable[..., dict[str, Any]]] = MappingProxyType(
    {
        "list_files": _list_files,
        "read_file": _read_file,
        "search": _search,
        "query_metrics": _query_metrics,
        "query_runs": _query_runs,
    }
)
TOOL_DESCRIPTIONS = (
    "list_files(); read_file(path, start_line, end_line); search(pattern, path_glob); "
    "query_metrics(metric, component, segment, start, end); query_runs(job, status)"
)


def call_tool(ctx: ToolContext, stage: str, name: str, args: dict[str, Any], reason: str = "") -> dict[str, Any]:
    if name not in TOOLS:
        ctx.trace.step(stage, "tool_rejected", "unknown tool", tool=name)
        return {"error": f"unknown tool {name!r}", "evidence_ids": []}
    ctx.budget.charge_tool()
    try:
        result = TOOLS[name](ctx, **{str(k): v for k, v in (args or {}).items()})
    except (AccessDenied, FileNotFoundError) as exc:
        result = {"error": f"refused: {exc}", "evidence_ids": []}
    except (TypeError, ValueError) as exc:
        result = {"error": f"bad arguments: {exc}", "evidence_ids": []}
    ctx.trace.step(
        stage,
        "tool_call",
        reason[:200],
        tool=name,
        args=_safe_args(args),
        evidence_ids=result.get("evidence_ids", [])[:20],
        error=result.get("error"),
    )
    return result


def _safe_args(args: dict[str, Any] | None) -> dict[str, Any]:
    return json.loads(json.dumps(args or {}, default=str))

"""Planned model runs on a frozen set, one incident at a time, in an order fixed before any result is seen.

Two plans share this runner:

- free tier: full Alibi only, capped by a daily request limit. An incident starts only when the requests left today
  cover the per-incident cap, so a daily limit never cuts an incident off part way.
- billed: full Alibi, then the plain-LLM baseline, with a hard stop on estimated cost (thinking counted as output).

Every attempted incident is recorded, including failures and fallbacks, in the same per-incident cache that
`alibi evaluate --resume` uses. Re-running continues where it stopped; nothing already done calls the model again.

    python -m evaluation.llm_run order --set heldout_v2 --seed 20261223
    python -m evaluation.llm_run run --plan free --set heldout_v2 --config config/gemini.yaml
    python -m evaluation.llm_run run --plan billed --set heldout_v2 --set heldout --config config/gemini.yaml
    python -m evaluation.llm_run score --set heldout_v2
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import sys
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from alibi.config import REPO_ROOT, AlibiConfig, load_config
from alibi.llm.provider import Provider, make_provider
from evaluation.run import _one_llm_version, render_markdown
from evaluation.score import Prediction, score_one, summarise
from simulator.sets import verify_frozen

DATA = REPO_ROOT / "evaluation" / "data"
RESULTS = REPO_ROOT / "evaluation" / "results_llm"
PLANS = REPO_ROOT / "evaluation" / "llm_plans"
LEDGER = RESULTS / "request_ledger.json"
QUOTA_TZ = ZoneInfo("America/Los_Angeles")  # Gemini free-tier daily limits reset at midnight Pacific

# Fixed before any model run (2026-12-23). Gemini 3.6 Flash list prices per million tokens; thinking is output.
PRICE_PER_M = {"gemini-3.6-flash": (0.75, 3.75)}
DAILY_LIMIT = 20  # GenerateRequestsPerDayPerProjectPerModel-FreeTier, as reported by the API's own 429
REQUEST_CAP = {"alibi_llm": 6, "plain_llm": 8, "alibi_llm_no_replay": 6}  # per incident, retries included


def _worst_step_usd(model: str, version: str, cfg: AlibiConfig) -> float:
    """Upper bound for one incident of one version: every capped request at 10k input and a full output."""
    pin, pout = PRICE_PER_M[model]
    out_tokens = cfg.llm.max_output_tokens + cfg.llm.truncation_headroom
    return REQUEST_CAP[version] * (10_000 * pin + out_tokens * pout) / 1e6


def usd(model: str, tokens_in: int, tokens_out: int) -> float:
    pin, pout = PRICE_PER_M[model]
    return (tokens_in * pin + tokens_out * pout) / 1e6


def make_order(name: str, seed: int) -> Path:
    names = sorted(p.stem for p in (DATA / name / "truth").glob("*.json"))
    order = names[:]
    random.Random(seed).shuffle(order)
    PLANS.mkdir(parents=True, exist_ok=True)
    path = PLANS / f"{name}_order.json"
    path.write_text(
        json.dumps({"set": name, "seed": seed, "fixed_at": dt.date.today().isoformat(), "order": order}, indent=1) + "\n"
    )
    return path


def _ledger() -> dict[str, Any]:
    return json.loads(LEDGER.read_text()) if LEDGER.is_file() else {}


def requests_today(model: str) -> int:
    day = dt.datetime.now(QUOTA_TZ).date().isoformat()
    return int(_ledger().get(model, {}).get(day, 0))


def _add_requests(model: str, n: int) -> None:
    led = _ledger()
    day = dt.datetime.now(QUOTA_TZ).date().isoformat()
    led.setdefault(model, {})[day] = int(led.get(model, {}).get(day, 0)) + n
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    LEDGER.write_text(json.dumps(led, indent=1) + "\n")


def _cache(name: str, version: str, incident: str) -> Path:
    return RESULTS / name / "_llm_cache" / version / f"{incident}.json"


def spent_usd(model: str, sets: list[str]) -> float:
    total = 0.0
    for name in sets:
        for f in (RESULTS / name / "_llm_cache").glob("*/*.json"):
            u = json.loads(f.read_text())["usage"]
            total += usd(model, int(u.get("tokens_in", 0)), int(u.get("tokens_out", 0)))
    return total


def run(plan: str, sets: list[str], cfg: AlibiConfig, provider: Provider, max_usd: float, daily_limit: int) -> str:
    model = provider.model
    versions = ("alibi_llm",) if plan == "free" else ("alibi_llm", "plain_llm")
    log: list[str] = []
    for version in versions:  # billed plan: full Alibi on every set first, then the baseline
        for name in sets:
            data = DATA / name
            if (data / "FROZEN.json").exists() and verify_frozen(data):
                raise RuntimeError(f"{data} no longer matches FROZEN.json")
            order = json.loads((PLANS / f"{name}_order.json").read_text())["order"]
            truths = {p.stem: json.loads(p.read_text()) for p in (data / "truth").glob("*.json")}
            for inc in order:
                cached = _cache(name, version, inc)
                if cached.is_file():
                    continue
                if plan == "free":
                    left = daily_limit - requests_today(model)
                    if left < REQUEST_CAP[version]:
                        log.append(
                            f"stopped before {name}/{inc}: {left} request(s) left today, an incident may need {REQUEST_CAP[version]}"
                        )
                        return _finish(log)
                else:
                    spent = spent_usd(model, sets)
                    if spent + _worst_step_usd(model, version, cfg) > max_usd:
                        log.append(
                            f"stopped before {name}/{version}/{inc}: ${spent:.3f} spent, the next step could pass ${max_usd}"
                        )
                        return _finish(log)
                provider.requests, provider.request_cap = 0, REQUEST_CAP[version]  # type: ignore[attr-defined]
                rec = _one_llm_version(version, inc, data / "bundles" / inc, RESULTS / name, cfg, provider, 1)
                sent = int(provider.requests)  # type: ignore[attr-defined]
                _add_requests(model, sent)
                rec.update(requests=sent, truth_kind=truths[inc].get("kind"))
                _attempt(name, version, inc, rec)
                if rec["quota"]:
                    # Not cached, so it runs again after the reset; the cut-off attempt stays in attempts.jsonl.
                    log.append(f"daily quota hit during {name}/{version}/{inc} after {sent} request(s); see attempts.jsonl")
                    return _finish(log)
                cached.parent.mkdir(parents=True, exist_ok=True)
                cached.write_text(json.dumps(rec, indent=1) + "\n")
                log.append(
                    f"{name}/{version}/{inc}: requests {sent}, tokens {rec['usage'].get('tokens_in', 0)}+"
                    f"{rec['usage'].get('tokens_out', 0)}, fallback {rec['fallback']}"
                )
    log.append("plan complete")
    return _finish(log)


def _attempt(name: str, version: str, inc: str, rec: dict[str, Any]) -> None:
    """Every attempt, completed or cut off, is appended here and reported."""
    path = RESULTS / name / "attempts.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {"at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"), "version": version, "incident": inc}
    row.update({k: rec[k] for k in ("requests", "fallback", "quota", "usage")})
    with path.open("a") as fh:
        fh.write(json.dumps(row) + "\n")


def set_used_today(model: str, n: int) -> None:
    led = _ledger()
    led.setdefault(model, {})[dt.datetime.now(QUOTA_TZ).date().isoformat()] = n
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    LEDGER.write_text(json.dumps(led, indent=1) + "\n")


def _finish(log: list[str]) -> str:
    return "\n".join(log)


def score(name: str, model: str) -> str:
    """Score every attempted incident of the planned versions. Incidents not yet run are listed, never guessed."""
    data = DATA / name
    truths = {p.stem: json.loads(p.read_text()) for p in (data / "truth").glob("*.json")}
    order = json.loads((PLANS / f"{name}_order.json").read_text())["order"]
    rows: dict[str, list[dict[str, Any]]] = {}
    summary: dict[str, Any] = {}
    for version in ("alibi_llm", "plain_llm"):
        recs = {inc: json.loads(_cache(name, version, inc).read_text()) for inc in order if _cache(name, version, inc).is_file()}
        if not recs:
            continue
        rows[version] = [score_one(truths[inc], Prediction(**rec["pred"])) for inc, rec in recs.items()]
        s = summarise(rows[version])
        falls = [inc for inc, rec in recs.items() if rec["fallback"]]
        s["llm_fallbacks"] = [len(falls), len(recs)]
        s["llm_fallback_incidents"] = falls
        s["not_run"] = [inc for inc in order if inc not in recs]
        s["requests"] = sum(int(r.get("requests", 0)) for r in recs.values())
        tin = sum(int(r["usage"].get("tokens_in", 0)) for r in recs.values())
        tout = sum(int(r["usage"].get("tokens_out", 0)) for r in recs.values())
        s["tokens"] = [tin, tout]
        s["estimated_usd"] = round(usd(model, tin, tout), 4)
        summary[version] = s
    result = {
        "set": name,
        "mode": f"with model {model}, {sum(len(r) for r in rows.values())} attempted incident run(s)",
        "note": (
            "Simulated incidents. This set had already been run in reduced (no-LLM) mode before these model runs. "
            "Incidents were run in a fixed order chosen by a recorded seed before any model result was seen."
        ),
        "incomplete": None,
        "summary": summary,
        "rows": rows,
    }
    out = RESULTS / name
    out.mkdir(parents=True, exist_ok=True)
    (out / "planned_results.json").write_text(json.dumps(result, indent=1) + "\n")
    md = render_markdown(result)
    for v, s in summary.items():
        md += f"\n{v}: not run yet: {', '.join(s['not_run']) or 'none'}; requests {s['requests']}; "
        md += f"tokens {s['tokens'][0]}+{s['tokens'][1]}; estimated ${s['estimated_usd']}\n"
    (out / "planned_results.md").write_text(md)
    return md


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m evaluation.llm_run")
    ap.add_argument("action", choices=("order", "run", "score"))
    ap.add_argument("--set", dest="sets", action="append", required=True)
    ap.add_argument("--seed", type=int, default=20261223)
    ap.add_argument("--plan", choices=("free", "billed"), default="free")
    ap.add_argument("--config", type=Path, default=REPO_ROOT / "config" / "gemini.yaml")
    ap.add_argument("--max-usd", type=float, default=5.0)
    ap.add_argument("--daily-limit", type=int, default=DAILY_LIMIT)
    ap.add_argument("--used-today", type=int, help="requests already used today on this key's project (sets the ledger)")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    if a.action == "order":
        for name in a.sets:
            print(make_order(name, a.seed))
        return 0
    if a.action == "score":
        for name in a.sets:
            print(score(name, cfg.llm.model or ""))
        return 0
    if a.used_today is not None:
        set_used_today(cfg.llm.model or "", a.used_today)
    provider = make_provider(cfg.llm)
    if provider is None or provider.model not in PRICE_PER_M:
        print("a priced model provider is required (see PRICE_PER_M)", file=sys.stderr)
        return 2
    print(run(a.plan, a.sets, cfg, provider, a.max_usd, a.daily_limit))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

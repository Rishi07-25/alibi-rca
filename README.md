# Alibi

**An incident root-cause agent for data platforms that proves its answer by replay.**
Team ACE, IITM FedEx SMART Center Hackathon, Shaastra 2027. Level 1: Observe, Detect, Investigate, Diagnose.

You give Alibi one abnormal signal and a folder of evidence: logs, metrics, changes, run history, lineage, and
optionally the pipeline SQL and data. It then works out on its own:

- whether this is a real incident or a false alarm
- what broke, where, and why
- a confidence level set by code, not by a language model
- the evidence behind every claim

When the bundle carries replay material, Alibi re-runs the pipeline in an isolated, offline DuckDB sandbox. It undoes
each suspect, then injects it alone, and measures how much of the symptom each one explains. A suspect that recovers
and recreates at least 80% of the symptom is **PROVEN**. Everything else is SUPPORTED, SUSPECTED or UNKNOWN, by
fixed rules.

## Setup (one command)

```
./scripts/setup.sh
```

This needs Python 3.11 or newer and uses `uv` when present. It installs pinned versions (`requirements.lock`),
generates the example bundle and runs the tests. With Docker:

```
docker build -t alibi .
docker run --rm -v "$PWD/out:/out" alibi
```

No network or API key is needed. By default Alibi runs in **reduced mode** (`--no-llm`):

- Detection, checks, replay and confidence rules are unchanged.
- Hypotheses and the written explanation are templated by code.

Reduced mode is labelled in every output.

## Run it

```
.venv/bin/alibi demo                                     # the running example, end to end
.venv/bin/alibi investigate path/to/bundle --out out/x   # any folder of evidence
.venv/bin/alibi investigate path/to/bundle --out out/x --no-replay
.venv/bin/alibi generate --set all                       # simulated dev and held-out sets
.venv/bin/alibi evaluate --set heldout_v2 --no-llm       # scored comparison against ground truth (also: heldout, dev)
```

A bundle is just a folder. Files are recognised by content first and by name second: JSON, JSONL, CSV, YAML, plain
logs, `git log` text and diffs, in many timestamp formats. Nothing is required. A bundle holding only a signal still
gives a report that says what is missing. Replay is used only when the bundle has a `replay/manifest.yaml`. The
format is in [docs/DESIGN.md](docs/DESIGN.md).

Each run writes three files:

- `package.json`: the full result. It is validated against the published schema
  [schemas/package.schema.json](schemas/package.schema.json).
- `report.html`: one self-contained page, generated only from `package.json`.
- `trace.jsonl`: one line per step: tool calls, checks, replay runs and decisions.

## Sample output (running example, reduced mode)

```
verdict: incident
root cause: f240528 - refactor: simplify timestamp handling in parser
confidence: PROVEN (undo recovered 94% and inject recreated 99% of the symptom (threshold 80% each))
contributor: EVT-782 - real but minor: undo recovers 1% and inject recreates 6% of the symptom; its 141 error lines are real but explain little of the symptom
rejected: data:fact_deliveries - this output shift is an effect of the root cause f240528, which is upstream of it
rejected: CFG-2618 - has an alibi: undo recovers 0%, inject recreates 0% of the symptom
rejected: DEP-1388 - lineage: customer_notifications is not upstream of ontime_kpi
```

The loud API errors are a real but minor contributor. The silent parser commit is the cause. Full outputs are in
[examples/outputs/running_example/](examples/outputs/running_example/).

## Results (simulated incidents only)

There are two held-out sets, each frozen before its only run, both scored in reduced mode. Set 2 uses a corrected
answer key: the simulator now measures whether a "red herring" really moves the metric.

| version | set 1: correct | set 1: wrong at high confidence | set 2: correct | set 2: wrong at high confidence |
|---|---|---|---|---|
| Alibi | 12/15 | 2/15 | 15/15 | 0/15 |
| Alibi without replay | 13/15 | 0/15 | 11/15 | 1/15 |
| Blame the loudest error | 8/15 | 6/15 | 7/15 | 7/15 |

Replay mainly buys calibration. Confidence levels matched the expected level 13/13 and 12/13 with replay, against
6/13 and 5/13 without it. On set 1, replay cost one incident; on set 2, it gained four. With 15 incidents per set,
treat these differences as small. [docs/RESULTS.md](docs/RESULTS.md) has both sets, why set 2 exists, and what was
not measured. The package, report and trace of every incident are in [outputs/](outputs/INDEX.md).

Every package ends at a human review gate (approve, reject or request more investigation). The agent cannot pass the
gate or mark anything as applied, and Level 2 fields are marked as not produced.

## Limits

- **Only tested on our own simulator.** All incidents come from one simulated parcel platform. The hidden incident
  format is unknown.
- **No language model has been used yet.** The Anthropic and OpenAI-compatible providers are written but untested
  with a real key. All numbers are from reduced mode.
- **Replay needs replay material.** That means SQL, input data and a manifest. Without it, Alibi stops at SUPPORTED
  or SUSPECTED.
  - Replay artifacts compose per target table, so two changes that rewrite the same table do not compose.
  - Failures in cloud services, auth and infrastructure are not replayable here. They rely on timing, lineage and
    control comparisons.
- **No business data, so severity is relative.** It is based on deviation and blast radius, not on money or SLA.
- **No remediation.** Level 2 is not built. `recommendation` is `null` and the package awaits human review.

## Documents

- [docs/DESIGN.md](docs/DESIGN.md): architecture and guardrails
- [docs/EXPLAINED.md](docs/EXPLAINED.md): code walkthrough and judge Q&A
- [docs/RESULTS.md](docs/RESULTS.md): evaluation results
- [docs/USAGE_DECLARATION.md](docs/USAGE_DECLARATION.md): models and tools used
- [docs/DECK_CHECK.md](docs/DECK_CHECK.md): which presentation claims are true
- [docs/DEMO.md](docs/DEMO.md): two-minute demo script
- [docs/PLAN.md](docs/PLAN.md) and [docs/PROGRESS.md](docs/PROGRESS.md): plan and progress log

## Licence

MIT; see [LICENSE](LICENSE). Third-party licences are listed in [THIRD_PARTY.md](THIRD_PARTY.md).

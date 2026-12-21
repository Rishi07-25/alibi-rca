# Alibi — Milestone 0 plan

Status: written 21 Dec 2026, before any code. Later milestones may change details; changes are recorded in `docs/PROGRESS.md`.

Missing inputs: `docs/problem_statement.pdf` and `prototype/alibi_replay_demo.py` were **not in the folder** when work started. This plan follows the brief (`ALIBI_CLAUDE_CODE_PROMPT.md`) only. If the official statement arrives and conflicts with this plan, the statement wins and the conflict will be listed here.

## 1. The project in my own words

An alert fires on a symptom (a KPI drops, a job fails). The cause is usually somewhere upstream and often silent. Alibi takes that one signal plus whatever read-only evidence exists (logs, metrics, run history, lineage, config, commits, past incidents) and produces a diagnosis: what broke, where, why, how sure we are, and what we could not check.

The difference from a plain LLM agent: Alibi does not stop at a plausible story. Every recent change is a *suspect*. Where replay material exists, each suspect is tested in a throwaway DuckDB copy of the pipeline — undo it in the broken state, inject it into the healthy state — and the numbers decide. Where replay is impossible, Alibi falls back to control comparisons (peers that did not get the change), then to timing and lineage, and says which one it used. The confidence level is computed by code from that evidence; the LLM only proposes hypotheses, chooses read-only tools and writes prose, and every sentence it writes must cite evidence that a checker verifies.

## 2. Architecture

One explicit state machine in `alibi/agent.py`. Code moves between stages; the LLM works inside stages 2 and 4 only.

```
signal ─► LOAD ─► DETECT ─► INVESTIGATE ⇄ (loop, max N) ─► REPLAY ─► DIAGNOSE ─► CHECK ─► REPORT
           │        │            │                           │           │          │
        gateway   stats/rules  LLM + read-only tools      DuckDB only   LLM prose  code: citations,
        (masking)                                         (no LLM)                  confidence level
```

| Module | Responsibility |
|---|---|
| `alibi/gateway/` | The only door to the bundle. `SourceAdapter` interface (local directory adapter now, HTTP later). Operations: `list`, `read`, `search`, `query`. Path traversal and escaping symlinks are refused. Masking happens here, before anything leaves the gateway. Every returned item is registered in the evidence store. |
| `alibi/bundle/` | Tolerant loader: classifies each file by name and content, parses JSON/JSONL/CSV/YAML/text logs/SQL/diffs, normalises into typed records, records what is missing or malformed. |
| `alibi/evidence.py` | Evidence store. Stable IDs of the form `relpath#Lnn` or `relpath#rN`, holding masked text and source location. Tracks which items were actually retrieved. |
| `alibi/detect/` | Baselines (median/MAD, same hour, same weekday), maintenance and seasonality checks, non-metric signals (job failure, error alert), alert grouping, severity, verdict. |
| `alibi/investigate/` | Lineage graph (upstream walk, blast radius), unified timeline, suspect extraction (commits, config, schema, permissions, deploys, source-data shifts, external events, error bursts), evidence for/against each suspect (lineage alibi, control comparison), LLM tool loop. |
| `alibi/replay/` | DuckDB sandbox with external access disabled and configuration locked, statement-type allowlist, time and memory limits, undo/inject/pairs, contribution shares, fidelity check against the observed signal. |
| `alibi/diagnose/` | Picks the root cause, applies the confidence rules (code only), runs the citation checker, builds causal chain, rejected suspects, missing evidence. |
| `alibi/llm/` | Provider interface, fake provider, `--no-llm` heuristic, schema validation with limited retries, prompts loaded from versioned files with hashes. |
| `alibi/report/` | `package.json` (Pydantic model + published JSON schema), `report.html` rendered only from the package (Jinja2, autoescape), `trace.jsonl`. |
| `playbooks/*.yaml` | One per failure class (9) plus `generic.yaml`. Discovered by globbing; no class names in agent code. |
| `simulator/` | Parcel-tracking platform generator with fault injector, seeded. |
| `evaluation/` | Dev and frozen held-out sets, ground truth stored outside bundles, scorer, comparison runner. |

No agent framework: the loop is about 100 lines and a framework would hide exactly the control flow judges want to read.

## 3. Bundle format (our documented format; loader also accepts others)

A bundle is a directory. **Only a signal is required.**

```
bundle/
  signal.json            required: the abnormal signal (or alert.json / signal.yaml / signal.txt)
  alerts.json|jsonl      other alerts around the same time
  logs/*.log|*.jsonl     plain text or JSON logs
  metrics/*.csv|jsonl    timestamp, metric, value, [component], [segment]
  runs/*.csv|json        job run history: job, started_at, ended_at, status, [rows], [error]
  lineage.yaml|json      edges [{from, to}] or {node: [upstream...]}
  config/*               pipeline config (data, never Alibi config)
  schemas/*              table schemas / data contracts
  changes.json|jsonl     change events: id, time, kind, component, summary, [scope], [diff_file]
  commits/*.diff|*.patch git diffs; `git log` text is also parsed
  events.json            external service / status-page events
  maintenance.json       planned maintenance windows
  incidents/*            past incidents
  replay/manifest.yaml   optional replay material (see below)
```

Signal fields are matched by synonyms (`metric|metric_name|name`, `value|observed|current`, `timestamp|time|ts|fired_at|observed_at`, `component|service|job|table|source`). A text-only signal is parsed for a timestamp and component names known from lineage.

Replay manifest (all paths relative to `replay/`):

```yaml
pipeline: [ingest.sql, parse.sql, kpi.sql]   # run in order, SQL only
tables: {scans: data/scans.csv}              # input tables, loaded before lockdown
config: {grace_minutes: "30"}                # exposed to SQL as table alibi_config(key, value)
metric_query: kpi_value.sql                  # returns one numeric column `value`
changes:                                     # one entry per replayable change
  - change_id: <id in changes.json>
    action: revert_sql | revert_config | restore_schema | replace_partition
    target: parse.sql | grace_minutes | scans
    before: before/parse.sql                 # healthy version
    after:  after/parse.sql                  # broken version (current)
```

The broken state is every change at `after`; the healthy state is every change at `before`. Undo = broken state with one change at `before`. Inject = healthy state with one change at `after`.

## 4. Confidence rules (code, `alibi/diagnose/confidence.py`)

- **PROVEN**: replay is faithful (broken replay reproduces the observed symptom within tolerance), undo recovery ≥ threshold and inject recreation ≥ threshold (threshold 0.80 in `config/alibi.yaml`). Applies to a single suspect or, if no single one passes, to a pair.
- **SUPPORTED**: no complete replay, but a control comparison backs the suspect: peers in scope of the change broke while peers outside it stayed healthy over the same window.
- **SUSPECTED**: only timing (before onset, inside the lookback window) and lineage (upstream of the symptom) match, with no evidence against.
- **UNKNOWN**: no suspect, contradictory evidence (e.g. the chosen suspect has a lineage or control alibi), or the root-cause claim fails the citation check. No root cause is named; missing evidence is listed.

## 5. Biggest risks

1. **Hidden bundle format.** The judges' incidents may look nothing like ours. Mitigation: tolerant content-based classification, signal-only path, every classification logged with its reason, generic fallback playbook, an LLM that can read raw files through the gateway.
2. **Most hidden incidents may have no replay material.** Then Alibi's headline feature does not run. Mitigation: the no-replay path (control comparison, lineage alibi, timing) is built and evaluated as a first-class path, and the levels say honestly that nothing was proven.
3. **Evaluating on our own simulator flatters us.** Held-out set with new seeds and unseen fault types reduces this but does not remove it. Results will be reported with that caveat.
4. **LLM not chosen yet.** Every LLM-dependent number (baseline comparison, token use, repeat-run stability with a real model) is blocked until a provider and key exist. Until then results are `--no-llm` only and labelled so.
5. **Timezones.** The running example is a timezone bug; naive timestamps are ambiguous. We record the assumed zone per source and keep the original string.
6. **Time.** Three days. Cut order from the brief is followed if needed.

## 6. Where I disagree with the brief (and what I'll do)

1. *Verdict "incident or false alarm".* A third outcome, `insufficient_data`, is needed when there is no history and no failure evidence. I'll add it rather than force a guess.
2. *"Same verdict across five runs."* In `--no-llm` mode this is deterministic by construction, so it proves little; it becomes meaningful only with a real model. I'll report it but say so.
3. *Baseline comparison without a model.* The plain-LLM baseline is built but cannot be run without a key. I'll add a clearly labelled naive heuristic ("blame the loudest recent error") only as a sanity check, never presented as the LLM baseline.
4. *Severity from business impact.* Hidden bundles probably carry no business data. Severity will use SLA/threshold info when present, else deviation size and blast radius, and the reason will say which inputs were used.
5. *Lineage alibi.* If a suspect's own output stayed healthy after the change, that is strong evidence against it even without replay. I'll use it for ranking and rejection, but it will **not** raise any suspect's level — the level table stays as written.

## 7. Questions that block something

1. **Which LLM provider and model?** (Blocks: real-model runs, the plain-LLM baseline, token/time numbers.) I'll build providers for Anthropic and OpenAI-compatible APIs behind the interface, leave them untested until chosen, and put the key in `.env` (git-ignored). Please don't paste the key in chat.
2. **Have the organisers said whether AI coding tools are allowed?** (Blocks: `docs/USAGE_DECLARATION.md` wording.)
3. **Do we know anything about the hidden incident format?** (Would change loader priorities.)
4. **Can you add `docs/problem_statement.pdf` and `prototype/alibi_replay_demo.py`?** Not blocking; I'll check for conflicts when they arrive.

Not blocking: I'll proceed through M1–M6 with the fake provider and `--no-llm`, and will not push to GitHub or run anything paid without asking.

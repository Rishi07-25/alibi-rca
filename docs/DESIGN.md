# Alibi: design

## 1. The idea

An alert fires on a symptom, such as a KPI dropping several steps downstream of the cause. Alibi starts from that one
signal and a folder of evidence. It decides whether the alert is real and lists every change and event that could
explain it. Each suspect is then tested with checks that can rule it out: timing, lineage, output health, and a
control comparison. When the bundle carries the pipeline SQL and data, Alibi **replays** the pipeline offline:

- **Undo** puts one suspect back to its healthy version: how much of the symptom disappears?
- **Inject** applies only that suspect to the healthy version: how much of the symptom appears?

A suspect is proven only when both reach 80%. Every other answer is labelled for what it is. Code sets the confidence
level; a language model, when one is used, proposes hypotheses and writes prose only.

## 2. Architecture

One explicit state machine in `alibi/agent.py`. There is no agent framework: the loop is short, and judges can read
the control flow directly.

```
LOAD ──► DETECT ──► INVESTIGATE ──► REPLAY ──► DIAGNOSE ──► REPORT
gateway   baselines   suspects,       DuckDB     pick leader,    package.json → report.html
masking   verdict     checks, LLM     sandbox    confidence,     trace.jsonl
injection             tools           (no LLM)   citation check
                          ▲                          │
                          └── evidence too thin: widen the window and loop (max 2) ──┘
```

| stage | module | what it does |
|---|---|---|
| Load | `gateway/`, `bundle/` | The only door to the bundle: list, read, search. Every byte is masked and scanned for instructions aimed at the agent. Files are classified by content first, then name. Records are normalised: timestamps go to UTC, with the original string and the assumed zone kept. |
| Detect | `detect/` | A robust baseline (median and MAD) over the same hour of day, and over the same weekday when there is enough history. Verdict is `incident`, `false_alarm` (weekly seasonality, planned maintenance) or `insufficient_data`. Job-failure and error-alert signals need no metric history. Related alerts are grouped by lineage and time. |
| Investigate | `investigate/` | Builds the lineage graph and a single timeline, then extracts suspects. Suspects are recorded changes and events, plus derived ones: output shifts at the first anomalous upstream node, error bursts, run failures. Checks: timing, lineage, output, control, runs. The LLM (if any) proposes hypotheses and asks for read-only tools. Code runs them under the budget. |
| Replay | `replay/` | Isolated replay of the pipeline. Fidelity check: the broken replay must reproduce the observed value. Then undo and inject per suspect, and pairs if no single suspect passes. |
| Diagnose | `diagnose/`, `llm/` | Code picks the leader in this order: replay pass, then pair, then check score. It sets the level and builds the causal chain and rejected suspects. Every claim must cite retrieved evidence IDs, and the citation checker removes those that fail. |
| Report | `report/` | A Pydantic `Package` with a published JSON schema. The HTML is rendered only from the package, with autoescape and a strict CSP. It opens with a one-screen summary and the human review gate; the detail sits below in collapsible sections, with evidence links throughout. |
| Dashboard | `ui/` | `alibi ui`: a local page that runs the same agent and shows its trace, then its package. Standard-library server on 127.0.0.1, other sites refused, strict CSP. Reviews go to a separate file. |

**Data sources.** Whatever the bundle holds: the signal (structured alert, job failure or free-text description),
logs, metrics, job run history, lineage, changes (commits and diffs, config, schema, deploys), external status events,
alerts, maintenance calendar, past incidents, service catalog, and optional replay material (SQL, input data,
manifest). All of it is read through the gateway; nothing is fetched from outside.

**Tool integrations.** The agent's tools are read-only functions over the bundle (`investigate/tools.py`: `list_files`,
`read_file`, `search`, `query_metrics`, `query_runs`) plus the DuckDB replay sandbox. The only
external integration is the optional model API (Gemini or Claude over HTTPS).

**Assumptions** (each is listed in the package under `assumptions` when it applies, apart from confirmed findings):
timestamps without a zone are UTC; without lineage, the alerting component is where the problem first shows; without
a maintenance calendar, no planned work covered the signal; a SUPPORTED or SUSPECTED leader is consistent with the
evidence but not proven.

**Evidence IDs.** Every item the gateway returns gets a stable ID:

- `logs/parser.log#L120` for a line, `#L12-L30` for a range
- `changes.json#r3` for a record
- `derived:shift:fact_deliveries` for something code computed, which lists the IDs it was derived from

The citation checker accepts only IDs that were retrieved in this run. A quoted fragment must actually appear in the
cited text.

## 3. Confidence rules (`alibi/diagnose/confidence.py`)

| level | rule |
|---|---|
| PROVEN | The replay is faithful, and undo ≥ 0.80 and inject ≥ 0.80 for the suspect (or for a pair, when no single suspect passes). |
| SUPPORTED | No passing replay, but a control comparison backs it: peers inside the change's scope broke, peers outside stayed healthy. |
| SUSPECTED | Only timing and lineage match, and nothing contradicts them. |
| UNKNOWN | Any of: no suspect; a hard check against the leader; replay explains too little; the root-cause claim fails the citation check. No root cause is named, and the missing evidence is listed. |
| NOT_APPLICABLE | False alarm. |

The 0.80 threshold and the 0.25 fidelity tolerance live in `config/alibi.yaml`. They were fixed before any
evaluation. Loudness (error lines attached) is recorded for every suspect but **never scored**. Loud, minor
contributors are the most common trap in on-call work.

**Severity and the human gate.**

- **Severity** (SEV1–SEV3) combines these inputs, and the reason names each one with its evidence:
  - business impact, from an optional service catalog in the bundle (tier, customer-facing, SLA per component)
  - SLA or threshold breach
  - relative deviation
  - downstream spread in the lineage
  - duration (onset to signal; over 6 h is at least SEV2) and data freshness (the stalest upstream input)

  Without a catalog, business impact is listed as missing. Repeat notifications of an alert are marked as
  duplicates; related alerts are grouped; the rest are listed as unrelated.
- **Human gate.** Every package ends at a gate whose only state is `awaiting_review`, with the options approve, reject
  and request more investigation. The Pydantic types make any other state impossible: `decision` can only be null
  and `applied` can only be false. The agent therefore cannot pass the gate or mark anything as applied.
- **Level 2.** The package has a `level2` block that says no Level 2 fields were produced.

## 4. The framework: playbooks

A failure class is one YAML file in `playbooks/`. There are 9 classes plus `generic.yaml`:

- pipeline, schema, sql, gcp, auth, infra_config, api_dependency, data_quality, app_code

Each file declares:

- the change kinds it covers
- regex patterns over evidence
- which evidence to fetch first, and the tools to offer
- the replay actions that apply
- what a fair control comparison is

`PlaybookSet.classify` scores each class: +2 for a matching change kind, plus up to 3 pattern hits. Below 2, it falls
back to `generic`. Playbooks are discovered by glob, and their hashes go into every package.

**Adding a class** means adding one file, `playbooks/<id>.yaml`. No code changes; `tests/test_playbooks.py` checks
this. If the class can be replayed, the bundle's manifest uses one of the four existing actions:

- `revert_sql`
- `revert_config`
- `restore_schema`
- `replace_partition`

A new kind of replay action is the one case that needs code, in `replay/runner.py`.

## 5. Replay

The bundle may contain `replay/manifest.yaml`:

```yaml
pipeline: [sql/ingest.sql, sql/parse.sql, sql/kpi.sql]     # SQL only, run in order
tables: {scans_feed: data/scans_feed.csv}                  # inputs, loaded before lockdown
config: {grace_minutes: "30"}                              # visible to SQL as alibi_config(key, value)
metric_query: metric.sql                                    # one numeric value
changes:
  - {change_id: f240528, action: revert_sql, target: sql/parse.sql, before: before/parse.sql, after: sql/parse.sql}
```

- **States.** Broken = every change at `after`. Healthy = every change at `before`.
- **Undo recovery** for suspect *i* = (undo value − broken) / (healthy − broken), where the undo state is broken
  with only change *i* set back to `before`.
- **Inject recreation** is the mirror image: healthy with only change *i* applied.
- **Matching.** A manifest entry is matched to a suspect by `change_id`, or by `match: {kind, component}` for
  unrecorded data shifts.
- **Sandbox.** Every run uses a fresh in-memory DuckDB with one thread and a memory limit:
  - Input CSVs are read through the gateway and written to a temp directory.
  - After loading, `enable_external_access=false` and `lock_configuration=true` are set.
  - Only SELECT, CREATE, INSERT, UPDATE, DELETE and DROP statements are allowed, checked by DuckDB's own parser
    before anything runs.
  - Each statement has a timeout that is also cut to the remaining time budget.
- **Never executed:** Python, shell or anything else from a bundle.

## 6. Guardrails (each has a test in `tests/test_rule*.py`)

1. **Read-only.** Only list, read and search exist. Paths that leave the bundle are refused (`..`, absolute paths,
   symlinks out, symlink loops). Files are opened read-only, and a full run leaves the bundle's bytes and tree
   unchanged.
2. **Isolated replay.** As in section 5.
3. **No hard-coding.** A test scans `alibi/`, `playbooks/`, `prompts/` and `config/` for every name the simulator
   can produce. It also checks that the agent never imports the simulator or the evaluation code.
4. **Grounded evidence.** A failing root-cause claim forces UNKNOWN. Other failing claims are removed and listed in
   the report.
5. **Untrusted data.** Bundle text reaches the LLM only inside `<untrusted_data>` tags. Six rule families flag text
   aimed at the agent. Tools, budget, confidence rules and the output path come only from code, config and the CLI.
6. **Sensitive data.** Masked at the gateway with stable placeholders (`<EMAIL_1>`), so the same person still
   correlates across files. Covers keys, tokens, passwords, emails, cards, government IDs, phones and person
   columns in CSVs.
7. **Honest uncertainty.** As in section 3.
8. **Budget.**
   - Wall clock: 180 s by default. The hard ceiling of 900 s cannot be configured higher.
   - Also capped: tool calls, tokens and loops.
   - Replay runs are cut to the remaining time. LLM calls stop 45 s earlier, so replay always gets its turn.
   - When the budget runs out, Alibi stops and reports the best result so far.
9. **Reproducible.** Pinned dependencies (`requirements.lock`). Every package records the prompt and playbook
   hashes, a config digest and the seed.
10. **Honest reporting.** Reduced mode (`--no-llm`) is labelled in every output. Numbers in `docs/RESULTS.md` come
    from `alibi evaluate`.

## 7. LLM use

- **Provider interface:** `llm/provider.py`, with a fake provider for tests and stdlib HTTP providers for Anthropic
  and OpenAI-compatible APIs. The OpenAI-compatible one has been run against Google Gemini (`gemini-3.6-flash`, free
  tier) on ten simulated incidents; the Anthropic one has not been run with a real key.
- **Failures:** a timed-out, refused or quota-limited call falls back to the code-only output for that step and is
  counted in `usage.llm_failed_asks`; a result with a fallback is never reported as a model result.
- **Prompts:** versioned files in `prompts/` with hashes.
- **Replies:** validated against Pydantic schemas with at most 2 retries; after that the model is ignored.
- **What the model may do:** propose up to 5 hypotheses, request read-only tools, and write the diagnosis prose.
- **What it may not do:** a confidence field in its reply is dropped. If it names a different root cause from the
  one code chose, code's choice is kept and the event is traced.
- **Reduced mode** replaces the model with code templates. Every check, replay and rule is unchanged.

## 8. Known limits

- **Evaluated only on our own simulator.** That is one parcel platform, so held-out sets reduce optimism but do not
  remove it.
  - On the first held-out set, two misses came from an answer key that counted a metric-moving "red herring" as
    innocent.
  - Answer key v2 fixes the simulator only and was applied to a new frozen set. Both sets are reported in
    `docs/RESULTS.md`.
- **The hidden format may differ.** The loader is tolerant and logs every classification decision, but it has only
  seen our formats.
- **Replay needs replay material.** Without SQL and data, the best possible level is SUPPORTED.
  - Cloud, auth and infrastructure failures are not replayable here.
  - Replay artifacts compose per target, so two changes rewriting the same table do not compose.
- **Control comparisons need a segment dimension** (for example, hubs). Without one, control stays `unknown`.
- **Business impact needs a service catalog.** Severity uses tiers, customer-facing flags and SLAs when the bundle has
  one, plus deviation, threshold breach, downstream spread and duration; without a catalog it says impact is unknown.
- **Little model-backed testing.** All scores are from reduced mode; model runs so far are listed in
  `docs/USAGE_DECLARATION.md`.

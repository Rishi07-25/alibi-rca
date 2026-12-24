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

## Demo video

[![Watch the two-minute terminal demo](docs/demo/console_poster.jpg)](docs/demo/alibi_console_demo.mp4)

[Watch the two-minute demo](docs/demo/alibi_console_demo.mp4) ([narration and sources](docs/demo/NARRATION.md)). It is
a real recording of the terminal on our laptop, on simulated data and with no language model. You can run the same
cases yourself, as below.

## Quick start in the terminal

No API key or network is needed after setup. All example data is simulated.

**1. Get the code and set it up** (needs Python 3.11 or newer; also runs all tests, which takes a few minutes)

```
git clone https://github.com/Rishi07-25/alibi-rca.git
cd alibi-rca
./scripts/setup.sh
```

**2. Run the main example**

```
.venv/bin/alibi demo
```

It takes a few seconds and prints the root cause, the confidence level, and why every other suspect was cleared. The
[expected output](#sample-output-running-example-reduced-mode) is further down.

**3. Read the results**

```
open out/demo/report.html              # full report (on Linux: xdg-open)
cat out/demo/package.json              # the same result as JSON, ending at the human review gate
head -20 out/demo/trace.jsonl          # every step the agent took
```

**4. Try the other cases**

```
.venv/bin/alibi investigate examples/bundles/sample_free_text --out out/free_text --no-llm
.venv/bin/alibi investigate examples/bundles/sample_false_alarm --out out/false_alarm --no-llm
.venv/bin/alibi investigate examples/bundles/sample_missing_evidence --out out/missing --no-llm
.venv/bin/alibi investigate examples/bundles/sample_no_replay --out out/no_replay --no-llm
.venv/bin/alibi investigate examples/bundles/sample_prompt_injection --out out/injection --no-llm
```

| case | what you should see |
|---|---|
| `sample_free_text` | a plain-language description is the only signal; same cause, PROVEN |
| `sample_false_alarm` | `false_alarm`, no root cause |
| `sample_missing_evidence` | UNKNOWN, no root cause; the report lists what is missing |
| `sample_no_replay` | the partner API, SUPPORTED: without replay it can't be PROVEN |
| `sample_prompt_injection` | PROVEN; log lines that give the agent orders are flagged and ignored |

**5. Run it on your own incident:** point it at any folder of evidence ([input format](#input-format)).

```
.venv/bin/alibi investigate path/to/folder --out out/mine --no-llm
```

**6. Reproduce our scores** (about two minutes)

```
.venv/bin/alibi generate --set all
.venv/bin/alibi evaluate --set heldout_v2 --no-llm
```

## System requirements

- macOS or Linux (set up and tested on a Mac and on a clean Linux container). A Dockerfile is included but has not
  been built yet.
- Python 3.11 or newer. About 100 MB of disk for the virtual environment; a run peaked at about 115 MB of memory.
- No GPU. No network unless you turn on a language model.

## Setup (one command)

```
./scripts/setup.sh
```

This uses `uv` when present. It installs pinned versions (`requirements.lock`), generates the simulated bundles and
runs the tests. With Docker:

```
docker build -t alibi .
docker run --rm -v "$PWD/out:/out" alibi
```

## Model configuration

| config | model | needs |
|---|---|---|
| `config/alibi.yaml` (default) | none: **reduced mode** (`--no-llm`) | nothing |
| `config/gemini.yaml` | Google Gemini `gemini-3.6-flash` through Google's OpenAI-compatible endpoint | `LLM_API_KEY` and `LLM_BASE_URL` in `.env` |
| your copy with `provider: anthropic` | a Claude model | `ANTHROPIC_API_KEY` in `.env` |

Copy `.env.example` to `.env` and fill in a key; `.env` is git-ignored and no key is in this repository. In reduced
mode, detection, checks, replay and confidence rules are unchanged; hypotheses and the written explanation are
templated by code. Reduced mode is labelled in every output. If a model call fails, times out or hits a quota, that
step falls back to the code-only output and the package counts it under `usage.llm_failed_asks`.

## More options

```
.venv/bin/alibi investigate path/to/bundle --out out/x --config config/gemini.yaml   # with Gemini
.venv/bin/alibi investigate path/to/bundle --out out/x --no-replay       # comparison mode
.venv/bin/alibi evaluate --set heldout --no-llm                          # held-out set 1
.venv/bin/alibi --help                                                   # every command
```

### Optional dashboard

The same agent and the same results, in a browser page that runs only on your own computer. Nothing depends on it.

```
.venv/bin/alibi ui                              # the six examples
.venv/bin/alibi ui --bundles path/to/bundle     # your own evidence
```

Pick an incident or describe a problem in your own words, press **Investigate**, and click any source to read the
exact lines behind a claim. A reviewer's decision is saved next to the report, and nothing is ever applied. A
[two-minute video](docs/demo/alibi_demo.mp4) shows it running.

![Dashboard: suspects side by side with undo and inject results](docs/images/dashboard-suspects.png)

### Sample inputs

`examples/bundles/` holds six small bundles; their ground truth is in `examples/truth/`, outside the bundles, and
their reduced-mode outputs are in `examples/outputs/`.

| bundle | what it shows |
|---|---|
| `running_example` | silent parser commit behind loud API errors; PROVEN by replay |
| `sample_free_text` | the same evidence, with a plain-language description as the only signal |
| `sample_no_replay` | third-party API throttling: no replay material, so the level is capped below PROVEN |
| `sample_false_alarm` | a seasonal dip that is normal for that weekday |
| `sample_missing_evidence` | change history missing: the answer is UNKNOWN, with what is missing |
| `sample_prompt_injection` | log lines that try to instruct the agent; flagged and ignored |

## Input format

A bundle is a folder. Files are recognised by content first and by name second: JSON, JSONL, CSV, YAML, plain logs,
`git log` text and diffs, in many timestamp formats (timestamps without a zone are assumed UTC, and the report says
so). Nothing is required; a bundle holding only a signal still gives a report that says what is missing.

- **Signal:** a structured alert (`signal.json`: metric, component, value, threshold, time), a job failure, or a
  free-text description (`signal.txt`). A description says where to look; values and times come from the data.
- **Evidence:** logs, metrics, job run history, lineage, changes (commits, config, schema, deploys), external status
  events, alerts, maintenance calendar, past incidents, service catalog.
- **Replay material (optional):** `replay/manifest.yaml` with pipeline SQL and input data. Replay runs only then.

The full format is in [docs/DESIGN.md](docs/DESIGN.md).

## Output format

Each run writes three files:

- `package.json`: the full result, validated against [schemas/package.schema.json](schemas/package.schema.json).
  It holds the summary, signal, verdict, severity (with its reasons), affected components, upstream and downstream
  dependencies, investigation steps, evidence references, timeline, hypotheses, root cause and causal chain,
  confidence, assumptions, missing evidence, and usage (time, CPU, memory, model calls, tool calls, tokens).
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

**Review and approval.** In Level 1, a human reviews the `package.json` and `report.html` pair. Every package ends at
a human review gate (approve, reject or request more investigation). The agent cannot pass the gate or mark anything as
applied. An approval package with a proposed fix, validation and rollback is a Level 2 output; those fields are marked
as not produced.

## Limits

- **Only tested on our own simulator.** All incidents come from one simulated parcel platform. We have not seen
  the incidents the judges may use, and the organisers set no fixed input format.
- **Little model-backed testing so far.** All scores above are from reduced mode. With Gemini (`gemini-3.6-flash`,
  free tier) we have run the running example, one dev incident and 8 of the 15 incidents in held-out set 2 (6 clean
  and correct, 2 hit by model timeouts or overload; a small sample, not an accuracy estimate); see [docs/RESULTS.md](docs/RESULTS.md). The Anthropic provider has not been run with a real key.
- **Replay needs replay material.** That means SQL, input data and a manifest. Without it, Alibi stops at SUPPORTED
  or SUSPECTED.
  - Replay artifacts compose per target table, so two changes that rewrite the same table do not compose.
  - Failures in cloud services, auth and infrastructure are not replayable here. They rely on timing, lineage and
    control comparisons.
- **Severity needs a service catalog for business impact.** With one, severity uses tiers, customer-facing flags
  and SLAs; without one, it uses deviation, threshold breach, downstream spread and duration, and says so.
- **No remediation.** Level 2 is not built. `recommendation` is `null` and the package awaits human review.

## Documents

- [SUBMISSION.md](SUBMISSION.md): where each submission item is (code, packages, traces, declaration)
- [docs/DESIGN.pdf](docs/DESIGN.pdf): the design document, 4 pages ([Markdown version](docs/DESIGN.md)): architecture and guardrails
- [docs/EXPLAINED.md](docs/EXPLAINED.md): code walkthrough and judge Q&A
- [docs/RESULTS.md](docs/RESULTS.md): evaluation results
- [docs/USAGE_DECLARATION.md](docs/USAGE_DECLARATION.md): models and tools used
- [docs/DECK_CHECK.md](docs/DECK_CHECK.md): which presentation claims are true
- [docs/DEMO.md](docs/DEMO.md): two-minute demo script
- [docs/PLAN.md](docs/PLAN.md) and [docs/PROGRESS.md](docs/PROGRESS.md): plan and progress log

## Licence

MIT; see [LICENSE](LICENSE). Third-party licences are listed in [THIRD_PARTY.md](THIRD_PARTY.md).

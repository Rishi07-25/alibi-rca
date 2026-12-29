# Alibi

**An incident agent for data platforms that proves the cause, rehearses the fix, and stops for a person to decide.**
Team ACE, IITM FedEx SMART Center Hackathon, Shaastra 2027. Levels 1 and 2: from signal to approval package.

You give Alibi one abnormal signal and a folder of evidence: logs, metrics, changes, run history, lineage, and
optionally the pipeline SQL and data. It then works out on its own:

- whether this is a real incident or a false alarm
- what broke, where, and why
- a confidence level set by code, not by a language model
- the evidence behind every claim
- what a person should change, with the risks, the impact, how to check it and how to undo it

When the bundle carries replay material, Alibi re-runs the pipeline in an isolated, offline DuckDB sandbox. It undoes
each suspect, then injects it alone, and measures how much of the symptom each one explains. A suspect that recovers
and recreates at least 80% of the symptom is **PROVEN**. Everything else is SUPPORTED, SUSPECTED or UNKNOWN, by
fixed rules.

It then rehearses the proposed fix in the same sandbox and compares every table row by row. A fix that repairs the
number but damages other rows is refused. **Nothing is ever applied.** Every run ends at a human gate, where a person
approves, rejects or sends the case back with a question.

## Demo video

[![Watch the demo](docs/demo/level2_poster.jpg)](docs/demo/alibi_level2_demo.mp4)

[Watch the demo, three and a half minutes](docs/demo/alibi_level2_demo.mp4) ([narration and sources](docs/demo/NARRATION.md)).
It is a real recording on our laptop, on test data that we made. It covers both levels: the cause, the rehearsed fix, a case
sent back with a question, and the approval. Then we break the live platform, and a small local model reads what the rules
can't. No language model runs in the other scenes. To run the same steps yourself, use
[docs/DEMO.md](docs/DEMO.md). The videos from Level 1 are in [docs/demo/](docs/demo/).

## Quick start in the terminal

No API key or network is needed after setup. All example data is simulated.

**1. Get the code and set it up** (needs Python 3.11 or newer; ends with a quick check, about a minute)

```
git clone https://github.com/Rishi07-25/alibi-rca.git
cd alibi-rca
./scripts/setup.sh
```

**2. Run the main example**

```
.venv/bin/alibi demo
```

It takes a few seconds and prints one screen: what broke, why, the loud suspects that were cleared, what to change, the
risk, and how to undo it. Then it stops at the human gate. The
[expected output](#sample-output-running-example-reduced-mode) is further down.

**3. Decide, as the reviewer**

```
.venv/bin/alibi review out/demo --by "Your name" --ask "Why not EVT-782? It has the most errors."
.venv/bin/alibi review out/demo/revision-2 --by "Your name" --approve
```

The first line sends the case back: Alibi investigates again and answers from the evidence. The second approves the new
package and prints the steps for the person who makes the change. Use `--reject "reason"` to turn it down.

**4. Read the results**

```
open out/demo/report.html              # full report (on Linux: xdg-open)
cat out/demo/package.json              # the same result as JSON, ending at the human review gate
cat out/demo/proposed_fix.patch        # the proposed change, as text; not applied
head -20 out/demo/trace.jsonl          # every step the agent took
```

**5. Try the other cases**

```
.venv/bin/alibi investigate examples/bundles/sample_free_text --out out/free_text --no-llm
.venv/bin/alibi investigate examples/bundles/sample_false_alarm --out out/false_alarm --no-llm
.venv/bin/alibi investigate examples/bundles/sample_missing_evidence --out out/missing --no-llm
.venv/bin/alibi investigate examples/bundles/sample_no_replay --out out/no_replay --no-llm
.venv/bin/alibi investigate examples/bundles/sample_prompt_injection --out out/injection --no-llm
```

| case | what you should see |
|---|---|
| `sample_free_text` | a plain-language description is the only signal; same cause, PROVEN, same fix |
| `sample_false_alarm` | `false_alarm`: change nothing |
| `sample_missing_evidence` | UNKNOWN: change nothing yet, and a list of what to collect |
| `sample_no_replay` | the partner API, SUPPORTED: the fix can't be rehearsed, so try it on a small part first |
| `sample_prompt_injection` | PROVEN; log lines that give the agent orders are flagged and ignored |

**6. Run it on your own incident:** point it at any folder of evidence ([input format](#input-format)).

```
.venv/bin/alibi investigate path/to/folder --out out/mine --no-llm
```

**7. Reproduce our scores** (a few minutes)

```
.venv/bin/alibi generate --set all
.venv/bin/alibi evaluate --set heldout_v5 --no-llm
```

## Ten minutes for a judge

| minutes | do | look at |
|---|---|---|
| 0 to 3 | `./scripts/setup.sh`, then `.venv/bin/alibi demo` | the paragraph at the top: symptom, cause, proof, fix |
| 3 to 5 | open `out/demo/report.html` | the replay chart, and the loud errors that were cleared by a measurement |
| 5 to 6 | `.venv/bin/alibi review out/demo --by "Your name" --ask "Why not EVT-782?"` | a question gets a measured answer, and nothing is applied |
| 6 to 7 | run `sample_missing_evidence` (step 5 above) | it says UNKNOWN and lists what to collect |
| 7 to 10 | break the live platform, below | change any line you like; Alibi only gets the alert |

## Break it live

A small parcel platform runs on your computer: a real Git repository with three SQL steps, one hour of parcels every few
seconds, logs, metrics and alerts. You break it, and its alert starts Alibi by itself. Use two terminals:

```
.venv/bin/alibi watch --source http://127.0.0.1:8800/evidence      # Alibi, waiting for an alert
.venv/bin/python -m live                                           # the platform, with a page to break it
```

- **Break it** with one of the five buttons, or edit any line of its SQL yourself. Alibi is not told what you did. It
  reads the platform over an address that answers only reads, and the page counts every attempt to write.
- **Read the answer** in the first terminal or on Alibi's page: the cause, the proof and the rehearsed fix.
- **Repair it yourself** with the patch. Alibi never applies it:
  `git -C out/live/repo apply ../../watch/run-1/proposed_fix.patch`. The next hour of parcels is healthy again.

The data is simulated, but the commits, the SQL runs, the failures and the repair are real. `live/` holds the platform.
Alibi's code never imports it.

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
runs a quick check. All 713 tests: `.venv/bin/pytest -q` (several minutes, no network, no key). With Docker:

```
docker build -t alibi .
docker run --rm -v "$PWD/out:/out" alibi
```

## Model configuration

| config | model | needs |
|---|---|---|
| `config/alibi.yaml` (default) | none: **reduced mode** (`--no-llm`) | nothing |
| `config/gemini.yaml` | Google Gemini `gemini-3.6-flash` through Google's OpenAI-compatible endpoint | `LLM_API_KEY` and `LLM_BASE_URL` in `.env` |
| `config/local.yaml` | Qwen3 8B on your own computer through Ollama. No key, no network, no cost. | Ollama and a model called `alibi-qwen3` (commands in the file) |
| your copy with `provider: anthropic` | a Claude model | `ANTHROPIC_API_KEY` in `.env` |

Copy `.env.example` to `.env` and fill in a key; `.env` is git-ignored and no key is in this repository. In reduced
mode, detection, checks, replay and confidence rules are unchanged; hypotheses and the written explanation are
templated by code. Reduced mode is labelled in every output. If a model call fails, times out or hits a quota, that
step falls back to the code-only output and the package counts it under `usage.llm_failed_asks`.

## More options

```
.venv/bin/alibi investigate path/to/bundle --out out/x --config config/gemini.yaml   # with Gemini
.venv/bin/alibi investigate path/to/bundle --out out/x --config config/local.yaml    # with the local model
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
exact lines behind a claim. You approve, reject or send the case back at the bottom of the page. A
[two-minute video](docs/demo/alibi_demo.mp4) shows the Level 1 version running.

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

A bundle is a folder, or the address of a read-only evidence source (`alibi investigate http://host/evidence`). Files are
recognised by content first and by name second: JSON, JSONL, CSV, YAML, plain logs, `git log` text and diffs, in many
timestamp formats (timestamps without a zone are assumed UTC, and the report says so). These exports are read as the
tools write them: Alertmanager and Prometheus, Google Cloud Monitoring, Logging and audit logs, BigQuery jobs, Airflow,
dbt, Kubernetes events, Terraform plans, OpenLineage, GitHub commits, status pages and tickets; since 28 December also Splunk
searches, Jenkins, Helm history, Slack exports, ServiceNow, Datadog events, Snowflake query history, change calendars,
mailboxes and certificate lists. Nothing is required; a bundle holding only a signal still gives a report that says what is missing.

- **Signal:** a structured alert (`signal.json`: metric, component, value, threshold, time), a job failure, or a
  free-text description (`signal.txt`). A description says where to look; values and times come from the data.
- **Evidence:** logs, metrics, job run history, lineage, changes (commits, config, schema, deploys), external status
  events, alerts, maintenance calendar, past incidents, service catalog.
- **Replay material (optional):** `replay/manifest.yaml` with pipeline SQL and input data. Replay runs only then.

The full format is in [docs/DESIGN.md](docs/DESIGN.md).

## Output format

Each run writes:

- `package.json`: the full result, validated against [schemas/package.schema.json](schemas/package.schema.json).
  It holds the summary, signal, verdict, severity (with its reasons), affected components, upstream and downstream
  dependencies, investigation steps, evidence references, timeline, hypotheses, root cause and causal chain,
  confidence, assumptions, missing evidence, the recommendation (action, justification, rehearsal, alternatives, risks,
  impact, validation, rollback), the state of the human gate, and usage (time, CPU, memory, model calls, tool calls, tokens).
- `report.html`: one self-contained page, generated only from `package.json`.
- `trace.jsonl`: one line per step: tool calls, checks, replay runs and decisions.
- `proposed_fix.patch` and `rollback.patch`: only when the recommendation changes a file. They start with "PROPOSED,
  NOT APPLIED".

`review.json` appears beside them only after a person decides with `alibi review` or in the dashboard. It holds the
decision, the name, the reason, the time and the SHA-256 of the exact package, report and patches that the person saw. If one
of them changes, the approval lapses. A package that was sent back and replaced by a newer one can no longer be approved.

## Sample output (running example, reduced mode)

```
running_example: on_time_share for CHN = 0.2431 (threshold 0.9) at 2026-11-11T08:00:00+05:30
----------------------------------------------------------------------------------------------------
on_time_share for CHN fell to 0.2431 from 10 Nov 23:30 UTC, where 0.9665 is usual. The cause is
f240528 in event_normalizer (“refactor: simplify timestamp handling in parser”). In a local copy of
the pipeline, undoing only this repaired 94% of the damage, and adding only this to a healthy copy
caused 99% of it. Proposed: revert f240528 in event_normalizer/timeparse.py, which worked in a
rehearsal on that copy. Nothing has been changed: a person decides.

What broke     f240528: refactor: simplify timestamp handling in parser
Why            timing: 30 min before the symptom began (2026-11-10T23:30:00Z); lineage:
               event_normalizer is 2 step(s) upstream of ontime_kpi; output:
               delivery_slack_min@fact_deliveries[CHN] turned abnormal at 2026-11-10T23:30:00Z (peak
               z 117.66); control: in-scope CHN broke; out-of-scope BLR, HYD, KOL stayed healthy.
Confidence     PROVEN: undo recovered 94% and inject recreated 99% of the symptom (threshold 80%
               each)
Not the cause  EVT-782: real but minor: undo recovers 1% and inject recreates 6% of the symptom; its
               141 error lines are real but explain little of the symptom
Not the cause  CFG-2618: has an alibi: undo recovers 0%, inject recreates 0% of the symptom
Recommended    Make a change. Revert f240528 in event_normalizer/timeparse.py. In rehearsal the
               metric went from 0.2431 to 0.9266, and no row that was right became wrong.
               +    if fmt == "v1":
               +        # legacy partner feeds send local time
               +        return ts - LOCAL_OFFSET
Risk           LOW: it reaches critical or customer-facing components: billing_extract,
               customer_notifications, eta_dashboard
Impact         The change is made in event_normalizer; 2 component(s) after it have to be
               recalculated; billing_extract, customer_notifications, eta_dashboard read the
               corrected numbers.
Check after    - Watch on_time_share@ontime_kpi[CHN]: At least 0.9 three times in a row. The
               rehearsal gave 0.9266. Expect it to stay a little short of the normal range, which
               starts at 0.9495 (usually 0.9665), because of what is left: EVT-782
               - Check the output of event_normalizer: The series that changed is back in its normal
               range
Roll back      Before the change, keep a copy of every table that will be recalculated; Apply
               rollback.patch, which brings f240528 back, and release again; Put the copies back if
               the recalculated tables are wrong
----------------------------------------------------------------------------------------------------
HUMAN GATE     Waiting for a person to approve, reject or send back. Nothing has been applied.
```

The loud API errors are a real but minor contributor. The silent parser commit is the cause, and the patch puts its lines
back. Full outputs, including a case sent back with a question, are in
[examples/outputs/running_example/](examples/outputs/running_example/).

## Results (simulated incidents only)

Three new sets, 56 incidents, each frozen before its first run. No language model.

| first run on unseen incidents | right |
|---|---|
| Real cause named, when there is one to find | 43/49 |
| No cause blamed, when it is a false alarm or the evidence is missing | 7/7 |
| The habit of blaming the loudest error, on the same two | 28/49 and 0/7 |
| Recommendation right in every check: action, target, exact file and value, effect, no harm | 50/56 |
| Alibi wrong at high confidence | 4/56 |

Sets 3 and 4 each showed faults in Alibi, which we fixed before the next set. On the last set, the recommendation was
fully right in 25 of 26. On the two Level 1 sets, Alibi was right in 12/15 and 15/15 (causes named: 10/12 and 12/12).
[docs/RESULTS.md](docs/RESULTS.md) has every set, every miss and what was not measured. The package, report and trace
of every incident are in [outputs/](outputs/INDEX.md).

**What the replay adds.** Over the first runs of all five frozen simulated sets (86 incidents), Alibi was right in 77 with
the replay and in 68 without it, and gave the expected confidence level in 75 of 78 against 28 of 78. The replay isn't free:
on set 1 it cost one right answer, and in all it made 6 errors at high confidence against 4 without it. Blaming the loudest
error was right in 43 and confidently wrong in 38.

**Other companies, other tools: the honest weak spot.** 108 incidents are written by hand in the export formats of common
tools, about other systems and with no replay material. Each set was frozen before its first run.

| set, 12 incidents each | written by | first run, no model | first run with Qwen3 8B on a laptop | current code, no model |
|---|---|---|---|---|
| tools 1 | us | 5 (the version before we started: 1) | not run | 12 |
| tools 2 | us | 6 | not run | 12 |
| tools 3, where half the incidents have to be understood, not matched | us | 6 | 6 | 6 |
| tools 4, where every cause has to be understood, or can't be found | us | 0 | 11 | 3 |
| **tools 5, blind** | a separate AI session that did not open Alibi's code | **1** | **2** | 10 |
| **tools 6, blind** | the same way | **2** | **2** | 9 |
| **tools 7, blind** | the same way | **1** | **1** | 3 |
| **tools 8, blind** | another company's AI (Gemini, in Antigravity), from a brief only | **1** | not run | 3 |
| **tools 9, blind** | the same way | **3** (the version before: 1) | not run | 3 |

Read the bold rows. **On folders that Alibi has never seen, from tools and layouts we didn't write ourselves, it names the
cause in 1 to 3 of 12.** In most of the others it says that it doesn't know. The last column only shows that the reasons can
be fixed once they are known. In all of these runs Alibi was **never wrong at high confidence**. The model runs on the
laptop itself, is asked only when the checks name no cause, and its answer never gets above SUSPECTED.
[docs/RESULTS.md](docs/RESULTS.md) says how fair each number is.

## Limits

- **Only tested on incidents that we made.** 105 come from our simulator and 108 are written by hand. We have not seen
  the incidents the judges may use, and the organisers set no fixed input format.
- **Without replay material and in a layout it hasn't met, Alibi seldom names the cause.** On the five blind tool sets it
  did in 8 of 60 (on the first three also 5 of 36 with the local model). It says so instead of guessing: UNKNOWN, or SUSPECTED with "confirm first".
- **We did not compare it with a plain language model** on a held-out set, so we make no claim about that.
- **The name on an approval is not checked.** `--by` records who said yes. A real installation would sign people in.
- **Little model-backed testing so far.** All scores on the simulated incidents are from reduced mode. The local model has run only on the hand-written ones. With Gemini (`gemini-3.6-flash`,
  free tier) we have run the running example, one dev incident and 8 of the 15 incidents in held-out set 2 (6 clean
  and correct, 2 hit by model timeouts or overload; a small sample, not an accuracy estimate); see [docs/RESULTS.md](docs/RESULTS.md). The Anthropic provider has not been run with a real key.
- **Replay needs replay material.** That means SQL, input data and a manifest. Without it, Alibi stops at SUPPORTED
  or SUSPECTED.
  - Replay artifacts compose per target table, so two changes that rewrite the same table do not compose.
  - Failures in cloud services, auth and infrastructure are not replayable here. They rely on timing, lineage and
    control comparisons.
- **Severity needs a service catalog for business impact.** With one, severity uses tiers, customer-facing flags
  and SLAs; without one, it uses deviation, threshold breach, downstream spread and duration, and says so.
- **A rehearsal is not production.** It covers the pipeline copy in the evidence. Fixes for cloud, access and
  infrastructure faults can't be rehearsed; they are marked so, and their risk is never LOW.
- **Alibi never applies a fix.** That is on purpose, also after an approval.

## Documents

- [SUBMISSION.md](SUBMISSION.md): where each submission item is (code, packages, traces, declaration)
- [docs/DESIGN.pdf](docs/DESIGN.pdf): the design document, 3 pages ([Markdown version](docs/DESIGN.md)): architecture and guardrails
- [docs/EXPLAINED.md](docs/EXPLAINED.md): code walkthrough and judge Q&A
- [docs/RESULTS.md](docs/RESULTS.md): evaluation results
- [docs/USAGE_DECLARATION.md](docs/USAGE_DECLARATION.md): models and tools used
- [docs/DECK_CHECK.md](docs/DECK_CHECK.md): which presentation claims are true
- [docs/DEMO.md](docs/DEMO.md): live demo script
- [docs/PLAN.md](docs/PLAN.md) and [docs/PROGRESS.md](docs/PROGRESS.md): plan and progress log

## Licence

MIT; see [LICENSE](LICENSE). Third-party licences are listed in [THIRD_PARTY.md](THIRD_PARTY.md).

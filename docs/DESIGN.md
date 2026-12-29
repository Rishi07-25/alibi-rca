# Alibi: design

## 1. The idea

An alert fires on a symptom, such as a KPI that drops several steps after the real fault. Alibi starts from that one
signal and read-only evidence, from a folder or an HTTP address that only answers reads. It decides whether the alert is real, tests every change and event that
could explain it, names the cause, and recommends a fix. Then it stops, and a person decides.

Two tests in an offline sandbox carry the whole design. When the evidence holds the pipeline's SQL and data:

- **Prove the cause.** *Undo* one suspect: how much of the damage goes away? *Inject* it alone into a healthy
  pipeline: how much of the damage comes back? A suspect is proven only when both reach 80%.
- **Rehearse the fix.** Run the pipeline with only the proposed fix, and compare every table it builds, row by row,
  with the healthy one. A fix is recommended only if it undoes at least 80% of the damage and no row that was right
  becomes wrong.

## 2. Architecture

One explicit state machine (`alibi/agent.py`), with no agent framework, so the control flow can be read directly.

```
LOAD ─► DETECT ─► INVESTIGATE ─► REPLAY ─► DIAGNOSE ─► RECOMMEND ─► REPORT ─► stop ║ human gate
gateway  baseline   suspects,      undo and   level by    pick a fix,    package.json  ║ approve
masking  verdict    checks, tools  inject     fixed rules rehearse it    report.html   ║ reject
                        ▲                         │                      trace.jsonl   ║ send back ─┐
                        └── evidence too thin ────┘                      *.patch                    │
                        ▲────────────── a new investigation, looking further back ──────────────────┘
```

| stage | what it does |
|---|---|
| Load (`gateway/`, `bundle/`) | The only door to the evidence: list, read, search. Text is masked and scanned for instructions aimed at the agent. Files are recognised by content first, then name; exports of more than 20 common tools are read as they are. Times go to UTC, and the original is kept. |
| Detect (`detect/`) | Median and MAD for the same hour of day and the same weekday. Verdict: `incident`, `false_alarm` (weekly pattern, planned maintenance) or `insufficient_data`. Related alerts are grouped by lineage and time. |
| Investigate (`investigate/`) | Lineage graph, one timeline, and suspects: recorded changes and events, output shifts, error bursts, failed runs. Checks: timing, lineage, output, healthy peers, job runs, and whether a new error names what the change altered. |
| Replay (`replay/`) | First a fidelity check: the broken replay must match the observed value (or stop with production's error), and undoing every change must bring back normal. Then undo and inject for each suspect, and for pairs if none passes alone. |
| Diagnose (`diagnose/`) | Code picks the leader and sets the level. Claims without valid evidence are removed. |
| Recommend (`remediate/`) | Section 4. Code only. |
| Report (`report/`) | A typed package with a published JSON schema. The HTML is rendered from the package alone and opens with a one-screen summary. |
| Human gate (`review.py`) | Section 5. The agent never imports it. |

**Data sources:** whatever the folder holds, all optional except a signal (an alert, a job failure or plain words):
logs, metrics, run history, lineage, changes with diffs, config, status events, alerts, maintenance calendar, past
incidents, service catalog, and replay material (SQL, input data, manifest). **Tools:** `list_files`, `read_file`,
`search`, `query_metrics`, `query_runs` and the DuckDB sandbox. The only outside service is an optional model API.

**Evidence IDs.** Everything read gets an ID, such as `logs/parser.log#L120`, `changes.json#r3` or `derived:replay`.
A claim must cite IDs retrieved in this run, and a quote must appear in the cited text.

## 3. Confidence and severity

| level | rule (fixed in code; a model cannot set it) |
|---|---|
| PROVEN | Faithful replay, and undo ≥ 80% and inject ≥ 80%, for one suspect or a pair |
| SUPPORTED | No passing replay, but peers inside the change's scope broke and peers outside stayed healthy; or a job worked until the change and never after it, and its new error names what the change altered |
| SUSPECTED | Timing and place fit and nothing contradicts them, or two suspects fit equally well |
| UNKNOWN | No suspect, contradicting evidence, or a root-cause claim that fails the citation check. No cause is named, and the missing evidence is listed. |

The 80% mark was fixed before any evaluation. The number of error lines is recorded for each suspect but **never
scored**, because loud and minor is the most common trap in on-call work. Severity (SEV1–SEV3) combines business
tier, customer-facing use and SLA from the catalog with threshold breach, deviation, spread, duration and freshness.

## 4. From cause to recommendation

**What may be proposed.** Each playbook lists the fixes that suit its failure class, in order of preference: revert
the commit, restore the old value, reverse a recorded change, restore access, move to the new credential, convert the
new input format, get bad data sent again, slow down, wait for the provider, hand over. Code keeps the ones the
evidence can support. A patch is built from the evidence itself: the reversed diff, or the one config line that holds
the changed value. A new input format is converted only if an exact rule turns every new value into a known old one.
If codes were replaced by numbers, Alibi asks the producer for the mapping instead of guessing it.

**Choosing.** Each fitting fix is rehearsed in order, and the first that passes is recommended. If the alert would
still fire, Alibi adds the fewest further fixes that clear it. The others stay in the package as alternatives with
their result, including "act on the loudest suspect instead" (it would undo 1% of the damage in our main example).

| what is known | decision |
|---|---|
| PROVEN | `make_change`, with the rehearsed fix |
| SUPPORTED | `make_change`, on the smallest part first |
| SUSPECTED | `confirm_first`: how to confirm the cause, then the fix |
| UNKNOWN, or not enough data | `investigate_more`: what to collect. No change is proposed. |
| False alarm | `no_change`, and a hint for the alert rule |
| Provider fault, or nothing fits | `wait` or `escalate` |

**What the package holds.** *Action*: file or setting, exact change, steps, owner. *Justification*: claims with
evidence. *Risks*, each with what to do about it, and a level from counted factors (unproven cause, no rehearsal,
critical consumers, permissions, outsiders, later changes to the same component). *Impact*: components changed,
recalculated and reading the result, the order to recalculate in, failed runs to repeat, and the cost of doing
nothing. *Validation*: checks before, after and for the next day, with pass marks from the baseline and the rehearsal.
*Rollback*: when, how, a patch, and what state it returns to.

## 5. The human gate

The agent's output type allows one state, `awaiting_review`, and `applied` can only be `false`. No code in the agent
can start a process, open a network connection for a change, or write outside the output folder. A person uses
`alibi review` or the dashboard:

- **Approve** needs a name, and a reason when the risk is HIGH. It is tied to the SHA-256 of the package, the report and
  the patches, so it lapses if one of them changes, and a package that was replaced can't be approved. Nothing is applied: the person gets the steps and the patch for the normal release process.
- **Reject** needs a reason, which is kept.
- **Send back** takes a question. Alibi investigates again, looks twice as far back, and answers by code: what undoing
  that suspect would do, the evidence for and against it, and what changed since the last package. A question cannot
  change the rules or the result.

## 6. Reusable framework

A failure class is one YAML file in `playbooks/`: what identifies it, which evidence to read first, how to replay it,
what a fair comparison is, and which fixes suit it with their risks and checks. There are nine classes (pipeline,
schema, SQL, Google Cloud, auth, infra and config, API dependency, data quality, application code) and a generic one.
A new class needs a new file and no code. A new source needs a reader in `bundle/loader.py`; a new kind of fix needs
one function in `remediate/options.py`.

**Sandbox.** Each run is a fresh in-memory DuckDB on copies of the data. Outside access is off and the configuration
is locked before any SQL runs, only an allowlist of statements is accepted, and time and memory are limited. Python
and shell from the evidence never run.

## 7. Guardrails (each has a test)

Read-only access, with paths and links out of the folder refused · isolated replay · no hard-coded incident names ·
grounded claims · evidence is data: text that gives orders is flagged and changes nothing · personal data and secrets
masked at the gateway · honest uncertainty · budget: 180 s by default, never above 900 s, with tool, token and loop
limits · reproducible: pinned versions, prompt, playbook and config hashes · honest labels: "no model" and "proposed,
not applied" are on every output.

**Language model (optional).** Code finds the cause when names, numbers and times connect. When they don't, a model can
be asked to pick one of the numbered evidence lines, even a small one on a laptop. Code checks the pick, and a model's word
alone never gets above SUSPECTED. A model may also suggest hypotheses and write the explanation. It cannot set the level, change the cause that code chose, or write or edit a proposed fix. If it fails, code-only
output is used and counted. We made the fix code-only on purpose: a reviewer can then trace every changed line back
to evidence.

## 8. Results and limits

On 56 new simulated incidents in three frozen sets, without a model, the first run named 43 of the 49 real causes, blamed
nothing in the 7 without one, and got the recommendation fully right in 50: action, target, exact file and value, effect, and
no harm. Blaming the loudest error named 28 of 49. Two sets showed faults that we then fixed. Details and misses are in
`docs/RESULTS.md`.

**Other systems.** On 48 incidents that we wrote in the formats of common tools, with no replay material, the first runs
without a model got 17 of 48. On 36 more, written by a separate session that had not opened the code, they got **4 of 36** (5
with Qwen3 8B on a laptop). On 24 written by Gemini from a one-page brief, the first runs got **1 of 12**, and after one round of
fixes **3 of 12** on the next set. So in a layout it has never met, Alibi mostly says that it does not know. It was never wrong at
high confidence on any of these 108.

**A platform to break.** `live/` runs a small pipeline that a person can break by hand, and its alert starts Alibi.

- **Only incidents that we made.** We have not seen the organisers' incidents, and formats may differ.
- **Rehearsal needs replay material.** Cloud, access and infrastructure faults have none, so their fixes are marked
  as not rehearsed, and their risk is never LOW.
- **The rehearsal covers the pipeline copy in the evidence,** not the live system or its later changes.
- **Patches are as good as the recorded diffs.** Values that were masked must be filled in by a person.
- **Two faults at once:** if one explains over 80% alone, it is named as the cause and the other as a contributor.

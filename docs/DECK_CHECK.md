# Deck check: which presentation claims are true in the code

Checked against the code on 2026-12-21; problem-statement rows added 2026-12-22; Level 2 rows added 2026-12-25. "True" means the code does it and a test would fail if it stopped.

| claim | verdict | where, and caveats |
|---|---|---|
| Replay runs only in a local copy, built from a read-only snapshot | **True** | Replay inputs are read through the read-only gateway (`replay/runner.py`), copied into a temp directory and loaded into a fresh in-memory DuckDB (`replay/sandbox.py`). External access is then disabled and configuration locked. Tests: `test_rule1_read_only.py` (the bundle is unchanged by a run) and `test_rule2_isolated_replay.py`. Caveat: it is a copy of the files in the bundle, not of a live production system. Alibi never connects to one. |
| The LLM never sets confidence | **True** | `diagnose/confidence.py` sets the level from replay and checks only. The LLM reply schema has no confidence field, and extra fields are ignored. Tests: `test_investigate.py::test_confidence_field_from_llm_is_ignored` and `::test_llm_cannot_pick_a_different_root_cause_than_the_evidence`. Caveat: tested with the fake provider; with Gemini on the running example, one dev incident and an 8-incident held-out sample, where code set every level. |
| Claims without matching evidence are removed | **True** | `diagnose/citations.py` removes claims citing unretrieved IDs or misquoting them. A failing root-cause claim forces UNKNOWN. Tests: `test_rule4_grounded.py`. Removed claims are listed in the report. |
| Secrets are masked before the LLM sees them | **True** | Masking happens in the gateway (`gateway/masking.py`), the only path from the bundle to anything else, LLM prompts included. Test: `test_rule6_masking.py` scans every output for planted secrets. Caveat: masking is pattern-based (keys, tokens, passwords, emails, cards, government IDs, phones, person columns). A secret in an unusual shape could get through. |
| A new failure class needs only a new playbook file | **Mostly true** | Playbooks are discovered by glob, with no class names in code. Test: `test_playbooks.py::test_new_class_is_a_new_file_only`. Caveat: a class that needs a *new kind* of replay action (beyond revert_sql, revert_config, restore_schema, replace_partition) needs code in `replay/runner.py`. |
| The report is generated from the JSON | **True** | `report/build.py` writes `package.json`, reads it back, and renders `report.html` from it only. Test: `test_rule10_honest_reporting.py::test_report_is_generated_only_from_package`. |
| These classes can usually be replayed: pipeline, schema, SQL, data quality and app code | **True in our simulator, unproven elsewhere** | All five reached PROVEN in our simulated sets *when the bundle shipped replay material* (manifest, SQL, data). One pipeline fault type (a skipped run) is not replayable even there. Real bundles may not carry replay material at all; then none of these can be replayed and Alibi stops at SUPPORTED or SUSPECTED. Suggest wording: "can be replayed when the bundle includes the pipeline SQL and input data". |
| Every incident stays within the 15-minute budget | **True by design, with a small overrun bound** | `budget.py`: the default wall clock is 180 s, and the hard ceiling of 900 s cannot be configured higher (test). Stages check the clock. Replay statements and LLM HTTP calls are cut to the remaining time. On a stop, the best result so far is reported (tests in `test_rule8_budget.py`). Caveats: loading the bundle and loading replay CSVs before lockdown are not interruptible. They are bounded by the 20 MB per-file cap. The longest measured run is 2.7 s, in reduced mode on simulated bundles. With Gemini on the free tier, runs took 49–180 s; one held-out incident hit the 180 s default budget because replies were slow, and stopped early with a lower, wrong answer (`docs/RESULTS.md`). |

## Problem statement, Level 1 (Observe, Detect, Diagnose)

| requirement | verdict | where |
|---|---|---|
| Related alerts are grouped into one incident | **True** | `detect/` groups alerts on the affected component and its lineage; the package lists `alerts.grouped` and `alerts.unrelated` with evidence links, shown in the report summary. |
| Severity is justified by business impact, SLA breach, downstream spread and duration | **True** | `diagnose/severity.py`. The reason names deviation, SLA breach, downstream count, duration (onset to signal), data freshness (stalest upstream input), and business impact from the bundle's service catalog (tier, customer-facing, SLA), each with evidence IDs. With no catalog, business impact is listed as missing evidence. Tests: `test_problem_statement.py`. |
| The first affected component is named | **True** | `first_affected_component`, with its basis, in the package and the report summary. |
| Every investigation loop-back is recorded | **True** | Each DIAGNOSE→INVESTIGATE loop is written to `trace.jsonl` and listed in the summary. Test: `test_investigate.py`. |
| The report opens with a one-screen summary, then expandable detail with evidence links | **True** | `report.html.j2`: summary, then the human gate, then collapsible `<details>` sections (Replay, Suspects, Hypotheses, Timeline, Blast radius, Evidence, Run). Test: `test_problem_statement.py` checks the order. |
| Every package ends at a human gate the agent cannot pass | **True** | `human_gate.state` can only be `awaiting_review`, `decision` only null, and `applied` only false. The options are approve / reject / request more investigation. Building a package with any other value fails validation (test). |
| JSON package, report and trace for every practice and evaluation incident | **True** | `outputs/<set>/<incident>/`, with `outputs/INDEX.md` (105 incidents). |
| Usage declaration with model, version, tokens and tool calls | **True** | `docs/USAGE_DECLARATION.md`. Reported scores used no model and 0 tokens; tool-call totals are given per set. The Gemini runs so far (model, calls, tokens, time) are listed separately. |
| Design document of at most 4 pages | **True** | `docs/DESIGN.pdf`, 3 pages. |
| One-command setup and instructions for any bundle | **True** | `./scripts/setup.sh`; `alibi investigate <bundle> --out <dir>` (README). The Dockerfile has never been built, so don't claim Docker works. |

## Problem statement, Level 2 (Recommend, Escalate)

| requirement | verdict | where |
|---|---|---|
| Recommended action with justification, risks, impact, validation and rollback | **True** | `recommendation` in the package, from `alibi/remediate/`. Tests: `test_recommend.py`. |
| Every fix is tested before a person sees it | **True when there is replay material** | `remediate/rehearse.py`. Without it, the status is `not_possible` and the report says so. Say "rehearsed when the evidence includes the pipeline". |
| A fix that damages other rows is refused | **True** | Row-by-row comparison of every table the pipeline builds, up to 200,000 rows a table. Test: `test_side_effects_are_caught`. |
| No change is applied, and the agent stops at the human gate | **True** | Types allow only `awaiting_review` and `applied: false`. Tests: `test_human_gate.py`. |
| Approve, reject or ask for more investigation | **True** | `alibi review` and the dashboard. An approval is tied to the SHA-256 of package, report and patches. The reviewer's name is typed, not checked: say "recorded", not "authenticated". |
| A language model can't write or edit the fix | **True** | The recommendation stage has no model call. |
| 50 of 56 recommendations fully right | **True, first runs, simulated** | Sets 3, 4 and 5 (`docs/results/heldout_v*_first_run.md`). Say "simulated", "first run" and "no model". |
| Causes: 43 of 49 named, 7 of 7 rightly blamed nothing | **True, same runs** | Don't say "right cause in 50 of 56": 7 of those had no cause to name. The video says it at 3:09, with a correction shown on screen. The loudest error names 28 of 49. |
| Works on incidents from tools it has never seen | **Mostly not** | Three blind sets by a separate session: 4 of 36 without a model, 5 of 36 with the local one. Two more by Gemini: 1 and 3 of 12. 0 wrong at high confidence. Say this before a judge finds it. |
| Reads the exports of real tools | **True, tested on files written for it, 24 of them by another AI** | 108 hand-written incidents (`evaluation/tool_formats/`). Say "in the export formats of common tools", never "real incidents". |
| 11 of 12 with a model on a laptop | **True, one run, small set** | `evaluation/results/tool_formats/v4_first_run_local_model.json`. We wrote the incidents and the prompt. Say "small test", and give the 3 of 12 without a model beside it. |
| A person can break the live platform | **True** | `live/`. 15 of 15 planned faults and 6 of 6 free edits, after fixes. Say "our own demo platform", not an accuracy. |

## Results to quote (reduced mode, no model, simulated incidents)

- **Held-out set 2:** Alibi got 15/15 correct, with 0/15 wrong at high confidence. The no-replay version got 11/15,
  with 1/15 wrong at high confidence.
- **Held-out set 1:** Alibi got 12/15 correct, with 2/15 wrong at high confidence. The no-replay version got 13/15,
  with 0/15.
- **Stability:** both held-out sets gave the same verdict in all 5 repeats (15/15).
- Quote both sets, not set 2 alone, and say why set 2 exists (`docs/RESULTS.md`).

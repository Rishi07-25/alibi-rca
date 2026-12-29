# Results

**Read this first.** Every incident here was made for this project: 105 come from our own simulator (`simulator/`), and 84
were written by hand in the export formats of common tools, 36 of them by a separate AI session that did not open Alibi's code. None is a real production incident. The scores below are from **reduced mode** (`--no-llm`), with no
language model, except in two places that say so: a [model on a laptop](#with-a-language-model-on-a-laptop-asked-only-when-the-checks-name-no-cause)
on the hand-written incidents, and a small free-tier sample (8 of the 15 incidents of held-out set 2) in [Held-out set 2 with Gemini](#held-out-set-2-with-gemini-free-tier-small-sample). There is no plain-LLM
score on a held-out set.

**Two parts.** [Level 2](#level-2-recommendations-and-three-new-held-out-sets) is the current version. Everything
from [the two Level 1 sets](#both-held-out-sets-side-by-side-alibi--full-version-reduced-mode) on is the record as it
was submitted for Level 1, and is unchanged.

## Three blind sets: 36 incidents by someone who had not seen the code

These are the hardest and fairest numbers in this file. After the 48 incidents below, which we wrote ourselves, a separate
Claude session wrote three more sets of 12 (`v5`, `v6`, `v7`), about other industries, in tools and layouts of its own choice,
some in German, Portuguese or Norwegian. It was told not to open Alibi's code; what it had seen is noted in each
`FROZEN.json`. Bundles, answers and a checksum were committed before the first run, and each set ran once.

| set | commit of the first run | first run, no model | first run with Qwen3 8B | later, once its misses were known, no model | wrong at high confidence |
|---|---|---|---|---|---|
| tools 5 (12) | 5668412 | **1/12** | **2/12** | 10/12 | 0 |
| tools 6 (12) | ed25630 | **2/12** | **2/12** | 9/12 | 0 |
| tools 7 (12) | 0b6f62b | **1/12** | **1/12** | 2/12 | 0 |

- **What this says.** In a folder whose layout it has never met, Alibi mostly does not name the cause. It ends in UNKNOWN, or
  in a wrong SUSPECTED, which means "confirm first". It was never wrong at SUPPORTED or PROVEN in any of these runs.
- **The fixes did not carry over.** We fixed the general reasons behind the misses of set 5, and set 6 still gave 2. We
  fixed those, and set 7 gave 1. What did improve is the reading: on set 7 the new code sees that there is an incident in 8 of
  12, where the version of 27 December mostly had "not enough data".
- **What is missing in most misses** is a link that a person makes from meaning: a mail that announces a new status code, a
  job that never started, a price list that was only valid until a date.
- **The "later" column is not a score.** It shows that the reasons were understood, nothing more.
- After set 7 we stopped adding layouts. Statements in a warehouse's query history, mailed notices and lists with expiry
  dates came last.

Files: `evaluation/tool_formats/v5` to `v7`, `evaluation/results/tool_formats/v5_first_run_*.json` to `v7_first_run_*.json`.

## Two more blind sets, written by another company's AI

On 29 December Gemini, running in Google's Antigravity, wrote sets `v8` and `v9` from a brief of one page
(`docs/helpers/job2_antigravity_blind_set.md`). It worked in an empty folder and could not read Alibi's code or the other sets.
Both were frozen before their first run. No language model ran inside Alibi.

| set | version submitted on 29 December (57eafd7) | newest version at that moment | wrong at high confidence |
|---|---|---|---|
| tools 8 (12) | 1/12 | 1/12 (94dd06c) | 0 |
| tools 9 (12) | 1/12 | **3/12** (2c40585) | 0 |

- **Set 8** showed one common reason: Alibi read the measurements in all 12 folders, but lost the time of alerts and changes when the
  time zone is part of the field name (`created_at_utc`), and could not tell which figure an alert such as `SUM(net_total)` means.
- **Set 9** is the fair test of the fix, because it was written without knowing it. This is the first time that a fix carried over to a
  blind set. The step is small: 3 of 12, and two of the three were already close (one is a case where "unknown" is right).
- In `b9_01` both versions name the right change by its ticket number. The answer lists only its commit, so it counts as wrong.
- `b9_08` was right before and is wrong now: an unrelated change close to the start is suspected instead ("confirm first").

Files: `evaluation/tool_formats/v8` and `v9`, `evaluation/results/tool_formats/v8_*.json` and `v9_*.json`.

## Other systems, other tools: 48 incidents we wrote by hand

Our simulator knows one company and one file format. The judges' incidents will look different, so we wrote four sets of
twelve about other systems, in the formats that real tools export (Alertmanager, Prometheus, Google Cloud Monitoring and
Logging, BigQuery, Airflow, dbt, Kubernetes, Terraform, OpenLineage, GitHub, status pages, tickets). None has replay
material, so nothing here can be PROVEN. Bundles, answers and a checksum were committed before the first run.
A cause counts only if the named root cause itself is the true change or fault, not if a cited file contains it.

| set | version before this work | first run | after fixes | wrong at high confidence |
|---|---|---|---|---|
| tools 1 (12) | 1/12 | 5/12 | 12/12 | 0 |
| tools 2 (12) | not run | 6/12 | 12/12 | 0 |
| tools 3 (12) | not run | 6/12 | 6/12 | 0 |
| tools 4 (12) | not run | 0/12 | 3/12 | 0 |

**The first-run column is the fair one: 17 of 36 on the first three sets, and 0 of 12 on the fourth.** The next column shows
that some misses could be fixed, and nothing more. In the first three sets Alibi said UNKNOWN in most misses, and in a few
named something else as SUSPECTED, which means "confirm first".

**Tools 4 was written to be out of reach for rules.** In eight incidents only the meaning of a chat message or a notice
explains the failure, and in four there is no cause to find. On the first run Alibi named the failing job's own error as the
SUSPECTED cause every time. That is not a cause, so now it says UNKNOWN when an error doesn't say why.

**What the first runs taught us.** The old version could not read these files. After the readers were in, the misses were
about joining facts: a new error that quotes the exact name a commit changed, a job that worked until a grant was removed,
two spellings of one component. Those became checks that work without lineage or metrics.

**Tools 3 needs understanding.** In half of its incidents the change and the failure share no word, name or number: "the
office DNS zone was moved" and "cannot resolve host". Code can't join those. This is where a language model could help, so
we measured one (below).

### With a language model on a laptop, asked only when the checks name no cause

The model is Qwen3 8B, run by Ollama on a team member's laptop (`config/local.yaml`): no key, no cost, and no data leaves
the computer. It sees the failure and the numbered lines that came before it, and answers with a line number. Code checks
that the line exists, came before the failure and does not try to instruct the agent. The level never goes above SUSPECTED.

| set | rules only, current code | rules and the local model | causes named by the model | wrong at high confidence |
|---|---|---|---|---|
| tools 4 (12), first run with a model | 3/12 | **11/12** | 8 | 0 |
| tools 3 (12), third try | 6/12 | 10/12 | 6 | 0 |
| tools 2 (12) | 12/12 | 12/12 | not asked | 0 |
| tools 1 (12) | 12/12 | 12/12 | 1 | 0 |

**How fair this is.** Tools 4 is the row to look at. Its incidents were frozen before the final prompt (`leads.v3`) was
committed, and no model had seen them before this run. But the same people wrote the incidents and the prompt, and the rule
that answers UNKNOWN came after the rules-only first run on this set. An outside set would be a harder test. On tools 3 the
prompt was changed after its results were seen: the first prompt named no right cause (6/12), and the second named two and
got 7/12.

**Where it was wrong.** In tools 4, one incident has no cause to find. The model said so, but the SUSPECTED answer from the rules
stayed. In tools 3, the model blamed a harmless note once, and missed a sudden rise in volume once. All three are
at most SUSPECTED, which means "confirm first". A question took 4 to 10 s and about 560 to 710 tokens.

Files: `evaluation/tool_formats/` and `evaluation/results/tool_formats/`. Run them with
`python -m evaluation.tool_formats.run --set v1`.

## The live platform

`live/` runs a pipeline that a person can break, and its alert starts Alibi (see the README). These are
checks of our own demo, not an accuracy estimate:

- **Five planned faults, three times each, on a team member's laptop** (2026-12-26, commit 7695fb9, no model, harmless
  errors switched on). The right cause came first 15 of 15 times. The nine faults in our own files were PROVEN. Of the six
  outside them (partner format, permission), four were SUPPORTED and two only SUSPECTED. From the fault to the package took
  12 to 33 s, and Alibi's own part of that 3 to 19 s. In the cloud the same investigation takes about 1.4 s. The
  laptop was busy with other programs, so Alibi waited for the processor about two thirds of the time.
- **The same 15 again after the fixes** (commit e28ad48): right cause 15 of 15, and every repair held. 13 at the expected
  level. The other two were a permission lost for the second and third time, which came out as SUSPECTED because the same error
  had been seen before. An error from an earlier outage no longer counts as old news, and a test covers it.
- **In the first round, one repair of the 15 did not hold.** A fix that was still uncommitted got swept into the next fault's commit. Alibi
  then rightly reverted that whole commit, and the older fault came back. The platform now commits hand edits before
  anything else, and a commit that touches several files is replayed and undone as one. Both have a test. The two
  SUSPECTED cases came from a tie between an old change and the new one. Now a change after which the metric stayed healthy
  steps back behind the one after which it broke.
- **Six edits that nobody had planned for** (a misspelt column, SQL that doesn't parse, the wrong event, a wrong time offset, a
  comparison turned around, a negative grace time). Three got no proper answer at first. After the fixes below, all six are
  PROVEN, and the proposed patch repaired the platform each time.

Two more faults of Alibi itself came to light here and nowhere else. When several repairs and faults followed each other, a
replay could compare against a "healthy" version that was itself broken, and Alibi blamed a repair as PROVEN. A replay now
counts only if undoing every change brings the metric back to normal. And a job that stops with an error had no replay at
all. Now the sandbox has to stop with the same error as production, and to run through without the change.
All 105 simulated incidents were run again after these changes: every cause, decision and score stayed the same, except one
development incident whose level rose from SUSPECTED to SUPPORTED, which is the expected level. The comparison version without
replay got one worse: on an incident of set 5 with two causes, it now names one of the two at SUPPORTED, which counts as wrong
at high confidence. The full version proves both causes there. The first-run tables below are unchanged.

## Level 2: recommendations, and three new held-out sets

**How it was scored.** The remediation answer key (`evaluation/remediation.py`) says what a sensible engineer would do
for each injected fault. It was written and committed before the recommendation stage ran on any held-out set. A
recommendation counts only if every check that applies holds:

- the right kind of action, or the right decision not to act
- aimed at the real cause
- the exact file and value, when a file has to change
- at least 80% of the damage undone, measured against the healthy value that the simulator recorded
- no row made worse and nothing unneeded changed
- every part of the package filled in, with evidence, and nothing applied

**First run on each frozen set.** These are the fair numbers: the version that ran had never seen the set.

| set (all simulated, no model) | real cause named | rightly blamed nothing | loudest error: cause named | recommendation fully right | wrong at high confidence |
|---|---|---|---|---|---|
| 3: 15 incidents, 4 new fault types | 12/13 | 2/2 | 8/13 | 12/15 | 1/15 |
| 4: 15 incidents, new combinations | 11/13 | 2/2 | 6/13 | 13/15 | 0/15 |
| 5: 26 incidents, every fault type once, conditions drawn at random | 20/23 | 3/3 | 14/23 | 25/26 | 3/26 |
| **together** | **43/49** | **7/7** | **28/49** | **50/56** | **4/56** |

"Rightly blamed nothing" counts false alarms and incidents whose evidence was removed. Until 28 December this table added the
two columns up and called 50/56 "cause right", which was wrong: in 7 of them there was no cause to name. Blaming the loudest
error gets 0 of those 7.

**With and without the replay**, first runs of all five frozen sets:

| set | right with replay | right without | loudest error | expected level with / without | wrong at high confidence with / without / loudest |
|---|---|---|---|---|---|
| 1 (15) | 12 | **13** | 8 | 13/13, 6/13 | 2, **0**, 6 |
| 2 (15) | **15** | 11 | 7 | 12/13, 5/13 | **0**, 1, 7 |
| 3 (15) | **14** | 12 | 8 | 14/14, 3/14 | 1, **0**, 6 |
| 4 (15) | **13** | 10 | 6 | 12/14, 2/14 | **0**, 1, 8 |
| 5 (26) | **23** | 22 | 14 | 24/24, 12/24 | 3, **2**, 11 |
| **together (86)** | **77** | 68 | 43 | 75/78, 28/78 | 6, 4, 38 |

The replay finds more causes and says far more often how sure one may be. It also loses: on set 1 it cost one right answer, and
because only it can say PROVEN, it has two more errors at high confidence.

**What the misses showed, and what we changed after each set.**

- **Set 3.** Two recommendations asked a partner to undo a change without saying how to check it or go back. One missed
  a second fault, because a bigger fault hid it from the undo test. Both were fixed: the inject test now counts too.
- **Set 4.** On a Sunday, the usual quiet volume just before a fault was read as the start of the fault, so an earlier,
  innocent change was blamed (SUSPECTED, "confirm first"). The day of the week is now checked for every point.
- **Set 5.** In `h5_auth_iam` a removed role and a loud partner error fit the evidence equally well, there was no replay
  material, and Alibi named the wrong one. A tie is now never more than SUSPECTED, so it says "confirm first" and names
  the other suspect. It still names the wrong one first. In the two-fault incidents, the cause names only the bigger
  fault, but the recommendation fixed both.

**Current version, run again on everything.** It has now been corrected with sets 3 to 5 in view, so these numbers are
optimistic.

| set | right: cause named, or rightly none | recommendation fully right | wrong at high confidence |
|---|---|---|---|
| development (19) | 19/19 | 19/19 | 0/19 |
| 1 (15) | 12/15 | 12/15 | 3/15 |
| 2 (15) | 15/15 | 15/15 | 0/15 |
| 3 (15) | 14/15 | 15/15 | 1/15 |
| 4 (15) | 15/15 | 15/15 | 0/15 |
| 5 (26) | 23/26 | 25/26 | 2/26 |

This was last run on 2026-12-29, twice for each incident: all 105 gave the same answer both times, and the same
causes and recommendations as before the reading and security changes of 28 December. One development incident without replay material went from
SUSPECTED to SUPPORTED, as its answer key expects. Set 1 went from 2 to 3 errors at high confidence: in
`ho_false_seasonal` Alibi now blames the partner errors as SUPPORTED instead of SUSPECTED. Those errors do drop rows in
that incident, which is the flaw in answer key 1 described below. Every table is in `docs/results/`:
`heldout_v3_first_run.md` to `heldout_v5_first_run.md`, and the `_final.md` files for the current version.

**What this does not show.** The same people wrote the simulator, the answer key and the agent. The rehearsal uses the
pipeline copy in the evidence, so a pass says that the fix works there. No recommendation was tried on a real system,
and the Gemini runs below are from Level 1, before there was a recommendation stage.

## Level 1 record

Reproduce with:

```
.venv/bin/alibi generate --set heldout      # refuses to run if the data no longer matches FROZEN.json
.venv/bin/alibi generate --set heldout_v2
.venv/bin/alibi evaluate --set heldout --no-llm --repeats 5
.venv/bin/alibi evaluate --set heldout_v2 --no-llm --repeats 5
.venv/bin/python -m evaluation.export       # copies every run's package, report and trace to outputs/
```

The package, report and trace of every incident are in `outputs/`, and `outputs/INDEX.md` lists them. They now come from
the Level 2 version; the Level 1 packages are in the Git history at commit `4d6c6c2`.

**Commit IDs.** On 2026-12-22 the author details on earlier commits were corrected, which changed every commit ID but
no file contents or dates. The packages in `outputs/` (except `outputs/llm/`) and `examples/outputs/` were last regenerated
on 2026-12-29. They record commits `41c8575`, `2317644` or `4812250`, because documents were committed while the runs went on.

## Both held-out sets side by side (Alibi = full version, reduced mode)

| measure | set 1: Alibi | set 1: no replay | set 1: loudest error | set 2: Alibi | set 2: no replay | set 2: loudest error |
|---|---|---|---|---|---|---|
| correct overall | 12/15 | 13/15 | 8/15 | 15/15 | 11/15 | 7/15 |
| root cause correct (real incidents) | 10/12 | 11/12 | 8/12 | 12/12 | 8/12 | 7/12 |
| wrong at high confidence (lower is better) | 2/15 | 0/15 | 6/15 | 0/15 | 1/15 | 7/15 |
| false alarms dismissed | 1/2 | 1/2 | 0/2 | 2/2 | 2/2 | 0/2 |
| missing evidence → UNKNOWN | 1/1 | 1/1 | 0/1 | 1/1 | 1/1 | 0/1 |
| confidence level as expected | 13/13 | 6/13 | 0/13 | 12/13 | 5/13 | 0/13 |
| cited evidence IDs that resolve | 218/218 | 232/232 | n/a | 211/211 | 226/226 | n/a |
| same answer in 5 repeats | 15/15 | not measured | not measured | 15/15 | not measured | not measured |
| median seconds per incident | 0.63 | 0.63 | ~0 | 0.62 | 0.62 | ~0 |

**Set 1** (frozen 2026-12-21, answer key 1) is the first-run record and is unchanged. Re-running it on
2026-12-22 with the current agent gave the same per-incident results (`docs/results/heldout_rerun_2026-12-22.md`).

**Set 2** (frozen 2026-12-22, answer key 2, commit `ed376a4`) was run once
(`docs/results/heldout_v2_first_run.md`).

**Why there is a second set.** Set 1 showed that the simulator's answer key could be wrong. Its "loud but minor"
partner-API herring drops about 4% of a hub's rows. When the real fault's symptom is small, that herring explains a
large part of the drop, yet the key still called it innocent.

- **The fix is in the simulator only.** Answer key 2 measures every change with the simulator's own pipeline: it
  applies each change alone and removes each change alone. It does not use the bundle's replay material or anything
  in the agent. A change that explains ≥ 20% of the drop counts as a cause. That 20% threshold was fixed before set 2
  was generated.
- **A consistency check.** The generator now refuses a "seasonal false alarm" whose changes actually move the KPI.
  For that one scenario in set 2, the herring is therefore batch_window instead of api_throttle.
- **What was not changed.** Set 2 uses new seeds (9101–9115) and the same scenario mix as set 1. I did not change
  the agent, the scorer or the 0.80 replay threshold in response to either set.

**What set 2 says.**
- Alibi with replay got every incident right with no high-confidence errors. Without replay, it got 11/15 and made
  1 high-confidence error. So on set 2, replay **did** help, where on set 1 it cost one incident.
- In set 2, the answer key promoted one herring to a cause (`h2_config_grace`), and Alibi's pair replay named exactly
  that pair. The analogous set-1 case was scored wrong under key 1.
- Set 2's two-fault case was answered correctly as a pair. Set 1's was not: there, one fault masked the other.
- One level mismatch: `h2_api_major_no_replay` came out SUPPORTED where the key expected SUSPECTED. The key's
  expected level is a generator heuristic, and Alibi had a control comparison backing it.
- The two sets are small, 15 incidents each. Treat the difference between them as noise-sized: 3 incidents on
  set 1, 4 on set 2.

## Held-out set 2 with Gemini (free tier, small sample)

### Day 1 (2026-12-23)

- **What ran:** full Alibi with `gemini-3.6-flash` (`config/gemini.yaml`), from a separate worktree at the frozen
  commit **2a0afc2**, on 2026-12-23 from 08:06 UTC. The packages record no git commit, because the worktree's
  `.git` is a file the version check does not read; the commit is recorded here instead.
- **Order and limits:** incidents in the order fixed before any model result by seed 20261223
  (`evaluation/llm_plans/heldout_v2_order.json`). Free tier: at most 20 requests a day, retries included, and an
  incident starts only if its cap of 6 requests still fits. No quota error was returned; the run stopped itself
  with 3 requests left.
- **Already seen:** set 2 had been run once in reduced mode (15/15) before this. No prompt, threshold, agent code or
  order was changed after seeing these results.

| # | incident | verdict | root cause | level (expected) | correct | same as reduced mode | model steps failed | requests | tokens in / out (thinking) | seconds |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | h2_false_seasonal | false alarm | - | n/a | yes | yes | 0 | 6 | 15,207 / 902 (0) | 114 |
| 2 | h2_gcp_pii | incident | GCP-40132 | SUPPORTED (SUPPORTED) | yes | yes | 0 | 3 | 9,127 / 1,931 (603) | 49 |
| 3 | h2_dq_mislabel | incident | CFG-6053 | SUSPECTED (PROVEN) | **no** | **no** (reduced mode: data:raw_scans, PROVEN) | 1 | 3 | 2,600 / 1,094 (262) | 180 |
| 4 | h2_config_grace | incident | CFG-5067 | PROVEN (PROVEN) | yes | yes | 2 (all) | 5 | 0 / 0 | 164 |

Totals: 17 requests, 9 model calls (8 valid replies, 1 reply with no JSON that was retried), 26,934 input and 3,927
output tokens, $0 (free tier; about $0.035 at list price).

**What the numbers say, without spin:**

- **Clean model results: 2 incidents** (1 and 2). Both are correct and match reduced mode.
- **Incident 4 is not a model result.** Both model steps failed (the first timed out after about 2 minutes, the
  second got Google's HTTP 503 "high demand"), so the whole run used the code-only output. It is correct because reduced mode is.
- **Incident 3 is a miss caused by the model's latency, not its reasoning.** The first reply took 96 s, and a
  later call was still waiting when the 180 s run budget ran out, before replay could prove the data-quality cause. Alibi stopped early and
  reported a config change at SUSPECTED. It did not claim high confidence, so it counts as wrong but not as
  confidently wrong. In reduced mode, the same incident is PROVEN and correct in about 1 s.
- **Remaining after day 1:** 11 of the 15 incidents (see day 2 below).
- **Sample size:** with 2 clean results, these numbers say nothing about accuracy with a model. They show that the
  model path works end to end, and that on the free tier latency and overload are the main risk.

- **Fix made after this run:** model calls can no longer use the last 45 s of the time budget
  (`budget.llm_reserve_seconds`), so replay and the report always get their turn. Incident 3 exposed this. The
  results above are unchanged and were not re-run with the fix; the frozen plan continues on 2a0afc2, without it.

Outputs: `outputs/llm/heldout_v2_free_tier_2026-12-23/` (packages, reports, traces, every attempt in
`attempts.jsonl`, and the run log).

### Day 2 (2026-12-24)

- **What ran:** the same frozen plan, continued from the same worktree at **2a0afc2** with `config/gemini.yaml`
  unchanged, on 2026-12-24 from 08:06 UTC, with the single key in `.env`. IPv4 and IPv6 to Google both worked, so no
  network workaround was used. The run started each next incident while its request cap still fitted and stopped
  itself with 4 of 20 requests left; no quota error was returned.

| # | incident | verdict | root cause | level (expected) | correct | same as reduced mode | model steps failed | requests | tokens in / out (thinking) | seconds |
|---|---|---|---|---|---|---|---|---|---|---|
| 5 | h2_false_maintenance | false alarm | - | n/a | yes | yes | 0 | 3 | 3,417 / 3,073 (2,043) | 96 |
| 6 | h2_infra_oom | incident | INF-4057 | SUPPORTED (SUPPORTED) | yes | yes | 0 | 5 | 6,992 / 3,349 (1,244) | 132 |
| 7 | h2_api_major_no_replay | incident | EVT-272 | SUPPORTED (SUSPECTED) | yes (cause right; level one step higher than expected, as in reduced mode) | yes | 0 | 4 | 9,091 / 2,376 (673) | 71 |
| 8 | h2_promise_rule | incident | BR-983 | PROVEN (PROVEN) | yes | yes | 0 | 4 | 7,606 / 3,976 (2,204) | 114 |

Totals for day 2: 16 requests, 15 model calls, all valid replies, no fallbacks, 27,106 input and 12,774 output
tokens, $0 (free tier; about $0.07 at list price).

### Both days together (8 of 15 incidents)

- **Clean model results: 6** (incidents 1, 2, 5, 6, 7, 8). All 6 are correct and match the reduced-mode answer.
- **Fallbacks: 2.** Incident 4 used only code-only output (correct, not a model result). Incident 3 lost one model
  step and was wrong at SUSPECTED, not at high confidence.
- **Wrong at high confidence: 0 of 8.**
- **Not run: 7** (h2_schema_ts_no_replay, h2_sql_unit, h2_auth_key, h2_tz_injection, h2_two_faults,
  h2_missing_evidence, h2_schema_ts). The deadline comes before the free tier could finish them.
- **This is a small sample, not an accuracy estimate.** Set 2 had been run in reduced mode before. On 7 of these 8
  incidents the run with the model gave the same answer as reduced mode; the exception is incident 3, where slow
  replies cost the replay step. The model mainly adds written hypotheses and prose; code still sets every level.

Outputs: `outputs/llm/heldout_v2_free_tier_2026-12-24/`.

## Protocol

- **Development set.** 19 incidents, seeds 101–119. I used these freely while building, so results on this set are
  optimistic by construction.
- **Held-out set.** 15 incidents, seeds 9001–9015, including 7 fault types never used in development. One of them
  is a failure class with no playbook (an unseen business rule). The set was generated and its file hashes were
  committed (`evaluation/data/heldout/FROZEN.json`, commit `ad81f30`) before Alibi was run on it.
- **Scorer.** `evaluation/score.py` was written before the first held-out run and has not been changed since.
  - A real incident counts as correct only if every true cause is named and nothing else is.
  - A false alarm counts as correct only if it is dismissed.
  - An incident whose evidence was removed counts as correct only if the answer is UNKNOWN with no root cause.
- **Replay threshold.** The threshold (0.80) was fixed in config on 2026-12-21, before any evaluation. It has not
  been changed.
- **Versions compared.**
  - `alibi`: reduced mode with replay.
  - `alibi_no_replay`: the same, with replay turned off.
  - `loudest_error`: the naive habit of blaming the suspect with the most error lines attached. It uses the same
    suspect list, never dismisses an alert, and presents every answer as certain.

## Held-out set 1, first run (2026-12-21), as published

| measure | alibi | alibi_no_replay | loudest_error |
|---|---|---|---|
| correct overall | 12/15 | 13/15 | 8/15 |
| root cause correct (real incidents) | 10/12 | 11/12 | 8/12 |
| root cause at least partly right | 12/12 | 12/12 | 9/12 |
| confidence level as expected | 13/13 | 6/13 | 0/13 |
| false alarms dismissed | 1/2 | 1/2 | 0/2 |
| missing evidence → UNKNOWN | 1/1 | 1/1 | 0/1 |
| high confidence and wrong (lower is better) | **2/15** | 0/15 | 6/15 |
| cited evidence IDs that resolve | 218/218 | 232/232 | n/a |
| same answer in 5 repeats | 15/15 | not measured | not measured |
| median seconds per incident | 0.63 | 0.63 | ~0 |
| tokens | 0 (no model) | 0 | 0 |

Full per-incident table: `docs/results/heldout_first_run.md`. Raw scores: `docs/results/heldout_first_run.json`.

### What the numbers say, without spin

- **Replay is not a free win on this set.** Without replay, Alibi got one more incident right and made no
  high-confidence errors. With replay, it made two. Replay's gain is calibration:
  - Expected confidence level: 13/13 with replay, 6/13 without.
  - Without replay, most correct answers stay at SUSPECTED or SUPPORTED, so they cannot be wrong at high
    confidence, but they also never reach PROVEN.
- **The naive loudest-error habit** was wrong at high confidence on 6 of 15 incidents and dismissed no false alarms.
- **The three misses.** All three come from the simulator's ground truth, not from a crash or a bad citation. I did
  not change the agent or the scorer to fix them.
  1. `ho_config_grace`: Alibi said PROVEN for a **pair**, the true config change plus the partner-API throttling
     event. Ground truth says the API event is a red herring. Alibi's replay measured it as real:
     - Undoing the throttling event alone recovers 39% of the drop.
     - Undoing the config change alone recovers 56%.
     - Undoing both recovers 100%.

     The simulator's "red herring" drops about 4% of the hub's rows. On this incident's small symptom (0.969 →
     0.887), that is a large share. I think the ground-truth label is wrong here and Alibi's answer is faithful to
     the data. Scored as wrong at high confidence.
  2. `ho_two_faults`: ground truth has two causes, a SQL unit bug and mislabelled source scans.
     - In the sandbox, replacing the mislabelled data alone recovers 92% and recreates 97% of the drop, so Alibi
       said PROVEN for the data shift alone.
     - It listed the SQL commit as a contributor at 3% undo and 8% inject.
     - The second fault mostly masks the first in this generator: mislabelled scans remove the rows the SQL bug
       acted on.

     Scored as wrong at high confidence, but partly right.
  3. `ho_false_seasonal`: a Sunday dip that should be dismissed.
     - The observed value (0.898) is below the Sunday baseline too (median 0.925, robust z = −5.9), so Alibi did
       not dismiss it.
     - It called it SUSPECTED, with no high-confidence claim.
     - The likely reason is the same API-throttling "herring", which in this simulator also lowers the metric. I
       have not proved this.

- **Shared lesson.** The simulator's "loud but minor" herring is not always minor. That is a defect in the ground
  truth, and it was fixed in the generator as answer key 2. Because that fix changes the data, it was applied only to
  a new frozen set (set 2, above). The numbers in this section stay as the first-run record.

## Development set (optimistic: built against it)

| measure | alibi | alibi_no_replay | loudest_error |
|---|---|---|---|
| correct overall | 19/19 | 18/19 | 11/19 |
| confidence level as expected | 17/17 | 7/17 | 0/17 |
| high confidence and wrong | 0/19 | 0/19 | 7/19 |
| same answer in 5 repeats | 19/19 | – | – |

Full table: `docs/results/dev_first_run.md`. The re-run on 2026-12-22, after the dev bundles were regenerated with
answer key 2 and a service catalog, gave the same numbers (`docs/results/dev_2026-12-22.md`).

## Not measured

- Anything with a language model beyond the eight-incident sample above: the plain-LLM baseline on a held-out set, full Alibi with an LLM on a whole set, and cost at scale. A token and
  cost estimate is in `docs/USAGE_DECLARATION.md`.
- Stability with a model. Reduced mode is deterministic, so 5/5 repeats agreeing there says little about how stable
  an LLM run would be.
- Real incidents. The organisers' own incidents are unknown.
- Whether the severity level matches what a business would say. The simulated bundles carry a service catalog, but nobody
  outside the team has judged the levels.
- Alibi against a plain language model on the same incidents. No such comparison was run, so none is claimed.

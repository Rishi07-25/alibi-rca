# Results

**Read this first.** Every incident here comes from this project's own simulator (`simulator/`). None is a real
production incident. Every score here is from **reduced mode** (`--no-llm`): no language model was used. The versions
that need a model (full Alibi with an LLM, and a plain-LLM baseline) have only run on two practice incidents with
Gemini, listed in `docs/USAGE_DECLARATION.md`. They have **no held-out score yet**.

Reproduce with:

```
.venv/bin/alibi generate --set heldout      # refuses to run if the data no longer matches FROZEN.json
.venv/bin/alibi generate --set heldout_v2
.venv/bin/alibi evaluate --set heldout --no-llm --repeats 5
.venv/bin/alibi evaluate --set heldout_v2 --no-llm --repeats 5
.venv/bin/python -m evaluation.export       # copies every run's package, report and trace to outputs/
```

The package, report and trace of every incident are in `outputs/`, and `outputs/INDEX.md` lists them.

**Commit IDs.** On 2026-12-22 the author details on earlier commits were corrected, which changed every commit ID but
no file contents or dates. The packages in `outputs/` and `examples/` were generated before that and record the code
version as `045501d`. That commit is now `07da45c`.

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

- Anything with a language model: the plain-LLM baseline, full Alibi with an LLM, token use, and cost. A token and
  cost estimate is in `docs/USAGE_DECLARATION.md`.
- Stability with a model. Reduced mode is deterministic, so 5/5 repeats agreeing there says little about how stable
  an LLM run would be.
- Real incidents, or bundles in a format other than this simulator's. The hidden Level 2 format is unknown.
- Severity in business terms. The bundles carry no business-impact data.

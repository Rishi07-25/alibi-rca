# Results

**Read this first.** Every incident here comes from this project's own simulator (`simulator/`). None is a real
production incident. All runs are in **reduced mode** (`--no-llm`): no language model was used, because no model has
been chosen yet. The versions that need a model (full Alibi with an LLM, and a plain-LLM baseline) are written in
`evaluation/` but **have not been run**, so this document has no numbers for them.

Reproduce with:

```
.venv/bin/alibi generate --set heldout   # refuses to run if the data no longer matches FROZEN.json
.venv/bin/alibi evaluate --set heldout --no-llm --repeats 5
```

## Protocol

- **Development set.** 19 incidents, seeds 101–119. I used these freely while building, so results on this set are
  optimistic by construction.
- **Held-out set.** 15 incidents, seeds 9001–9015, including 7 fault types never used in development. One of them
  is a failure class with no playbook (an unseen business rule). The set was generated and its file hashes were
  committed (`evaluation/data/heldout/FROZEN.json`, commit `1fef928`) before Alibi was run on it.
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

## Held-out set, first and only run (2026-12-21)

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
  truth, and it should be fixed in the generator. Fixing it changes the data, so the fix needs a **new** frozen
  held-out set with new seeds. The numbers above stay as the first-run record.

## Development set (optimistic: built against it)

| measure | alibi | alibi_no_replay | loudest_error |
|---|---|---|---|
| correct overall | 19/19 | 18/19 | 11/19 |
| confidence level as expected | 17/17 | 7/17 | 0/17 |
| high confidence and wrong | 0/19 | 0/19 | 7/19 |
| same answer in 5 repeats | 19/19 | – | – |

Full table: `docs/results/dev_first_run.md`.

## Not measured

- Anything with a language model: the plain-LLM baseline, full Alibi with an LLM, token use, and cost.
- Stability with a model. Reduced mode is deterministic, so 5/5 repeats agreeing there says little about how stable
  an LLM run would be.
- Real incidents, or bundles in a format other than this simulator's. The hidden Level 2 format is unknown.
- Severity in business terms. The bundles carry no business-impact data.

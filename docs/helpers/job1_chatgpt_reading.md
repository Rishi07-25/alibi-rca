# Job 1: read incident evidence in layouts Alibi has never met

You are working in a copy of Alibi, a read-only root-cause agent for data platforms. Read `CLAUDE.md` first: its rules bind you.

**Problem.** Alibi finds causes well once it has read the evidence, but in an unknown layout it often misses the metric, the changes
or the symptom and ends as UNKNOWN. On practice set v7 it is right in 2 of 12 incidents, on v6 in 9 and on v5 in 10.

**Goal.** Make the reading more general. For each wrong incident in v7, then v6 and v5, find which piece was not read (symptom, time of
onset, change record, component name, dependency, error) and why. Fix the general reason. Prefer a few broad rules about what a table,
log, diff, ticket or chat message is over many rules for single tools. A new blind set in other layouts will judge the result, so
code that only helps these practice files is worth nothing.

**You may change only** `alibi/bundle/*.py` and `alibi/detect/freetext.py`, and add `tests/test_reading_more.py`.

**Never**
- put incident IDs, file names, commits, company, table or person names from any practice set, the simulator or the live platform into code
- touch confidence rules, thresholds, existing tests, anything under `evaluation/`, or the gateway, replay and review code
- let a guess look like a fact: when two readings are possible, leave the record out or keep it weak. A wrong cause at SUPPORTED or
  PROVEN is much worse than UNKNOWN
- run anything from a bundle, use the network, install packages, or read outside this folder

**Check yourself** (run parts side by side; never the whole suite)
```
.venv/bin/python -m evaluation.tool_formats.run --set v7      # also v1 to v6: none may get worse
.venv/bin/pytest -q tests/test_reading_*.py tests/test_rule3_no_hardcoding.py tests/test_loader.py tests/test_tool_formats.py
.venv/bin/ruff check . && .venv/bin/ruff format --check alibi tests
```

**Tests.** For every general rule, one test with an invented example that differs from the practice files, and one test that a similar
but harmless input is not misread.

**Stop after 25 minutes** with a working state. End with: the rules you added, the scores of v1 to v7 before and after, and what you
are unsure about. Honest and small beats large and doubtful.

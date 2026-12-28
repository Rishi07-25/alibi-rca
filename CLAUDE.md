# Alibi: working rules for future sessions

Alibi is an incident root-cause agent for data platforms (IITM FedEx SMART Center Hackathon, Shaastra 2027, Team ACE).
Brief: `ALIBI_CLAUDE_CODE_PROMPT.md`. Plan: `docs/PLAN.md`. Progress log: `docs/PROGRESS.md`.

## Rules that must never be broken (each has a test in `tests/test_rule*.py`)

1. **Read-only.** All bundle access goes through `alibi/gateway` (list, read, search only). Never write to a bundle.
   Path traversal and links leaving the bundle are refused.
2. **Isolated replay.** Bundle SQL runs only in `alibi/replay/sandbox.py`: in-memory DuckDB, data copied to a temp dir,
   external access disabled, configuration locked, statement allowlist, time and memory limits. Never run Python or
   shell from a bundle.
3. **No hard-coding.** No incident IDs, error strings, table names or expected answers in `alibi/`, `playbooks/`,
   `prompts/` or `config/`. `tests/test_rule3_no_hardcoding.py` scans for simulator names.
4. **Grounded evidence.** Every claim cites a retrieved evidence ID; `alibi/diagnose/citations.py` removes claims that
   fail. A failing root-cause claim forces UNKNOWN.
5. **Untrusted data.** Bundle text is wrapped in `<untrusted_data>` for the LLM and scanned by
   `alibi/gateway/injection.py`. Tools, budget, confidence rules and output path come only from code/config/CLI.
6. **Sensitive data.** `alibi/gateway/masking.py` masks at the gateway with stable placeholders (`<EMAIL_1>`).
7. **Honest uncertainty.** Code sets the level (`alibi/diagnose/confidence.py`). UNKNOWN names no root cause and lists
   what is missing.
8. **Budget.** `alibi/budget.py`; hard ceiling 900 s cannot be configured higher.
9. **Reproducible.** Pinned deps, prompt and playbook hashes, config digest in every package.
10. **Honest reporting.** Never invent numbers or results. Reduced mode (`--no-llm`) is labelled everywhere.

11. **Never apply.** No code may apply a change, and only `alibi/review.py`, on a person's command, records a decision.
    A proposed change comes from code and evidence, never from a model.

Never weaken a test or special-case an incident to make a test pass. The replay threshold (0.80) was fixed on
2026-12-21 before any evaluation; do not tune it on results. The
remediation answer key (`evaluation/remediation.py`) and the frozen sets may not change either. Never commit `.env` or keys.

## Commands

```
./scripts/setup.sh                      # venv + install (or: docker build -t alibi . )
.venv/bin/pytest -q                     # all tests, no network or key needed
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/alibi investigate <bundle> --out <dir> [--no-llm] [--no-replay]
.venv/bin/alibi generate [--set dev|heldout|examples|all]
.venv/bin/alibi evaluate --set heldout_v5 --no-llm
.venv/bin/alibi demo
.venv/bin/alibi review <out> --by NAME [--approve | --reject WHY | --ask QUESTION --bundle <bundle>]
.venv/bin/alibi watch --source <url>    # wait for alerts, investigate each one (POST /alert)
.venv/bin/python -m live                # the live platform to break, http://127.0.0.1:8800
.venv/bin/python -m evaluation.tool_formats.run --set v1|...|v7 [--config config/local.yaml --out DIR]
.venv/bin/alibi ui [--bundles <dir>] [--port 8765] [--llm] [--no-browser]   # local dashboard
python -m alibi.report.schema           # republish schemas/package.schema.json after changing the package model
```

## Layout

```
alibi/agent.py          state machine: LOAD -> DETECT -> INVESTIGATE -> REPLAY -> DIAGNOSE (-> loop) -> RECOMMEND -> REPORT
alibi/gateway/          read-only access (folder or http_source.py), masking, injection flags
alibi/bundle/           tolerant loader and records; formats.py and exports.py read the exports of common tools; tables.py, prose.py
alibi/detect/           baselines (median/MAD), verdicts, non-metric signals; freetext.py and derived.py find the figure a report means
alibi/investigate/      lineage, timeline, suspects and checks, LLM tools; leads.py asks a model only when the checks name no cause
alibi/replay/           sandbox and undo/inject runner
alibi/diagnose/         confidence rules, severity, citation checker
alibi/remediate/        Level 2: options from playbooks, patches, input adapters, rehearsal, the recommendation (code only)
alibi/review.py         human gate: approve, reject, send back. The agent must never import it
alibi/llm/              provider interface, fake provider, HTTP providers (untested with a real key), reduced mode
alibi/report/           package model (schema), builder, HTML template; short.py writes the opening paragraph
alibi/ui/               local dashboard: stdlib server on 127.0.0.1, one session per run, static page (no build step)
playbooks/              one YAML per failure class + generic.yaml; `remediation:` lists its fixes in order
prompts/                versioned prompt files
simulator/              parcel-platform generator and fault injector (never imported by the agent)
live/                   the platform a person can break: Git repo, hourly SQL runs, alerts, faults, page (never imported by the agent)
evaluation/tool_formats seven frozen sets of 12 hand-written incidents; v5 to v7 are the blind ones in tool formats
evaluation/             scoring and comparison runner; generated data under evaluation/data (git-ignored)
```

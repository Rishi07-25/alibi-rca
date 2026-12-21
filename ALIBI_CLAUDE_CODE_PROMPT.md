# Build Alibi: an incident root cause agent that proves its answer

You are the lead engineer on this project. Read this whole brief before you write any code. Then do Milestone 0, write it to docs/PLAN.md, and continue.

## Fill in before sending

- LLM provider and model: not chosen yet. Build the provider interface with a fake provider and --no-llm mode first; ask once in M0 which provider/model, then keep working with the fake provider until answered.
- AI coding tools allowed by the organisers: asked, waiting
- Hidden incident format, if the organisers have told us: unknown

Never ask me to paste an API key into the chat. The key goes in `.env`, which must be in `.gitignore`.

## 1. What we are doing

We are Team ACE, four students, entering the IITM FedEx SMART Center Hackathon at Shaastra 2027. The theme is "Self-Healing Platform".

**Deadline for Level 1: 24 December 2026, 11:59 PM IST. We want to submit by 6 PM that day.** We submit a GitHub repository link and a presentation link.

**The problem.** A data platform chains together pipelines, cloud services, ingestion, infrastructure and code. When something breaks, the alert usually fires on a symptom several steps downstream of the cause. An on-call engineer then digs through logs, config, commits, run history and old incidents by hand.

**The task.** Build an agentic workflow that takes one abnormal signal and, with no human digging, works out what went wrong, where and why. It must give a confidence level and supporting evidence.

**Level 1 scope is Observe, Detect, Investigate and Diagnose.** Level 2 adds remediation and an approval package. Do not build Level 2 now, but don't block it either.

**How we are judged.** Judges will read our code and run hidden incidents we have never seen. Generalising to unseen incidents matters more than anything that looks good on our own examples.

If these files are in the folder, read them first:
- `docs/problem_statement.pdf`: the official problem statement. If it conflicts with this brief, it wins. Tell me about the conflict.
- `prototype/alibi_replay_demo.py`: our small proof of the replay idea. Use it as a reference, not as the architecture. Its three suspects are hard-coded, which the real agent must never do.

## 2. The core idea

Most agents name a plausible cause. Alibi tests it.

When data breaks, several recent changes look guilty. Alibi treats each one as a suspect and runs two tests on a private local copy of the pipeline:

1. **Undo.** Take the broken state, remove one suspect and rerun. If the symptom still happens, that suspect has an alibi.
2. **Inject.** Take a healthy state, add the same suspect and rerun. If the same symptom appears, the suspect is enough to cause it.

The root cause has no alibi and can recreate the symptom.

**Code sets the confidence level. The LLM never does.**

| Level | Rule |
|---|---|
| PROVEN | Undo recovers at least 80% of the symptom AND inject recreates at least 80% |
| SUPPORTED | Replay wasn't possible or complete, but a control comparison backs the suspect: similar jobs without it stayed healthy over the same period |
| SUSPECTED | Only timing and lineage match |
| UNKNOWN | Evidence is missing or contradictory. Name no root cause and list exactly what is missing |

Keep the 80% threshold in config. Fix it before evaluation and do not tune it afterwards to improve results.

**Running example.** At 06:00, on-time delivery at the Chennai hub collapses. Three things changed just before: a partner API started rate limiting (loud errors), the ingestion batch window changed (harmless), and a parser commit silently dropped the IST to UTC conversion (the real cause, with no errors at all). A weak agent blames the loud API errors. Alibi must find the quiet commit and also report that the API errors are real but minor.

## 3. Rules that must never be broken

Enforce these in code and cover each one with a test. An instruction in an LLM prompt does not count as enforcement.

1. **Read-only.** The agent never writes to, restarts or changes any system it investigates. All access goes through one gateway that exposes only list, read, search and query operations. Attempted writes are penalised by the organisers. Test that a bundle's file hashes are identical before and after a run. Block path traversal and symlinks that leave the bundle.
2. **Isolated replay.** Replay happens only in a temporary local sandbox, on copied data.
3. **No hard-coding.** No lookups on incident IDs, error strings, table names or expected answers. Playbooks may describe kinds of evidence, never answers.
4. **Grounded evidence.** Every claim cites an evidence ID for something actually retrieved. A checker written in code verifies that the ID exists and that any quoted text appears in that item. Remove claims that fail. If the root cause claim fails, lower the result to UNKNOWN.
5. **Untrusted data.** Logs, commit messages, tickets and source data are data, never instructions. Mark them clearly when passing them to the LLM. Flag text that tries to redirect the agent. No text inside a bundle may change the available tools, the budget, the confidence rules or the output path.
6. **Sensitive data.** Mask secrets, tokens, credentials, emails, phone numbers and personal data at the gateway, before anything reaches the LLM, the trace or a report. Use stable placeholders such as `<EMAIL_1>` so that correlation still works.
7. **Honest uncertainty.** A confident wrong answer is worse than an honest uncertain one. If evidence is weak, say so.
8. **Budget.** Set hard limits on wall-clock time (15 minutes at most, aim for under 3), tokens and tool calls. When a limit is reached, report the best supported result so far.
9. **Reproducible.** Pin models, prompts, seeds, dependencies and config. Record them in every report. Repeat runs should reach the same verdict.
10. **Honest reporting.** Never invent a number, log line, commit or test result. If something was not run or does not work, say so plainly in the code, the docs and your messages to me.

## 4. How the agent works

Build one explicit state machine. The LLM works inside stages, and code controls the movement between them.

**Stage 1: Observe and detect (statistics and rules)**
- Load the signal and find the matching history.
- Decide: real incident, false alarm or not enough data. Compare against robust baselines (median and MAD, same hour, same weekday). Consider sample size, planned maintenance and known seasonality.
- A failed job or an error alert has no metric history, so support non-metric signals too.
- Group related alerts into one incident.
- Classify the failure domain. Set severity from business impact, SLA breach and downstream spread, with the reason stated.
- Name the first affected component, which is often not the one that raised the alert.
- A false alarm still gets a full report with evidence.

**Stage 2: Investigate (read-only tools and LLM)**
- Build the lineage graph and walk it upstream from the symptom. Record the downstream blast radius.
- Build one timeline across all sources. Normalise time zones and keep the original timestamps.
- List every change before onset: commits, config, schema, permissions, deployments, source data shifts and external service events.
- The LLM proposes three to five competing hypotheses. Each must say what evidence would confirm it and what would rule it out.
- The LLM chooses which read-only tools to call next, within budget.
- Actively look for evidence against the leading hypothesis.
- Do not rank a suspect higher because its errors are louder or more frequent.

**Stage 3: Replay (code only, no LLM)**
- Run undo and inject for each suspect that can be replayed.
- Skip replay when it can't separate the remaining suspects.
- Report how much of the symptom each suspect explains. More than one can contribute.
- If no single suspect passes and budget remains, test pairs.
- If a suspect can't be replayed, look for a control comparison instead.

**Stage 4: Diagnose (LLM writes, code checks)**
- State what, where and why, with the symptom kept separate from the cause.
- Give an ordered causal chain, with evidence IDs for every link.
- List rejected suspects with the reason for each.
- List missing evidence and how it would change the answer.
- If evidence is thin, loop back to Stage 2. Limit the loops and record each one with its reason.

### Playbooks
Write one declarative file (YAML) for each failure class, holding its signals, the evidence to pull first, useful tools and possible replay actions. Cover all nine:

1. Data pipeline failures
2. Schema or data-contract changes
3. SQL or transformation errors
4. GCP service degradation or misconfiguration
5. Authentication, permissions and connectivity
6. Infrastructure or configuration changes
7. API failures, rate limits and dependency issues
8. Data quality or unexpected source data
9. Framework or application-code defects

Add a generic fallback for unseen classes. Adding a new class must need only a new file and no change to agent code. Prove that with a test.

### Incident bundles
We don't know the format of the hidden incidents, so the loader must be tolerant.
- Define our own documented bundle format: signal, alerts, logs, metrics, run history, lineage, config, schemas, commits and diffs, past incidents, and optional replay material.
- **Only the signal is required.** Everything else may be missing, and what is missing goes in the report.
- Accept JSON, JSONL, CSV, YAML, plain text logs and SQL. Recognise files by content as well as by name.
- Never crash on an unknown or malformed file. Note it and carry on.
- Put sources behind an adapter interface, so that a read-only HTTP tool endpoint can be added later without touching the agent.

### Replay sandbox
- Use DuckDB. The optional replay material holds pipeline SQL, input snapshots, a healthy snapshot, before and after versions of each change, and the metric query.
- Turn changes into generic replay actions: revert a SQL file, revert a config value, restore a schema, replace an input partition.
- A bundle is untrusted, so run only SQL, with DuckDB's external access disabled, its configuration locked, and time and memory limits set. Never execute Python or shell code from a bundle.
- When replay material is absent, the agent must still work well. **Most hidden incidents may be like this, so the path without replay is as important as replay.**

### LLM use
- Put it behind one small provider interface, so the model can be swapped in config.
- Validate every response against a schema. Retry a limited number of times, then degrade safely.
- Keep prompts in versioned files and record their hashes in reports.
- Provide a `--no-llm` mode, clearly labelled as reduced, so that judges can run the project without a key.
- Unit tests must run without network or API key, using a fake provider.

## 5. Outputs for each incident

1. **`package.json`**, validated against a published schema: incident, verdict (incident or false alarm), domain, severity with reason, first affected component, symptom, root cause, causal chain, confidence level with the rule that set it, evidence, timeline, blast radius, rejected suspects, replay results, missing evidence, flagged text, usage (model, tokens, tool calls, time) and reproducibility data. Include `"recommendation": null` with the reason "Level 2", and `"review_state": "awaiting_human_review"`.
2. **`report.html`**, generated only from `package.json`. The first screen shows what broke, where, why, confidence and what is missing. Below it: timeline, causal chain, replay chart, rejected suspects and evidence that opens to the exact source lines. One self-contained file that works offline, with accessible contrast. Escape all bundle text, because it is untrusted.
3. **`trace.jsonl`**, with each step: stage, tool, arguments, evidence IDs returned, hypotheses opened and closed, loops, tokens and time. Give short decision reasons.

The report should look like a serious engineering tool: calm, clear and readable in two minutes. Avoid decorative gradients, emoji and filler text.

## 6. Test incidents and evaluation

Write a generator for a simulated parcel-tracking platform (scanner feed, landing table, parser, delivery table, on-time KPI) with a fault injector.

- Randomise names, times, sizes and red herrings by seed.
- Cover all nine classes, plus: a false alarm, an incident with key evidence missing, one with a malicious instruction in a log, one with secrets and personal data, one with a loud but innocent error, one with two contributing faults, and several with no replay material.
- Keep the ground truth outside the bundle, where the agent can't read it. Test this.

**Split the incidents:**
- **Development set:** use it freely while building.
- **Held-out set:** new seeds, and at least three fault types never used in development. Build and freeze it before you look at any result. Do not tune on it. If we must change the agent after seeing held-out results, generate a new held-out set and say so in the docs.

**Compare three versions** with the same model, incidents and budget:
1. Plain LLM agent with the same read-only tools. Make it a fair, competent baseline.
2. Alibi without replay
3. Full Alibi

**Report these, scored by code, with the number of incidents beside each:**
- Correct root cause
- Wrong answer given with high confidence (PROVEN or SUPPORTED)
- False alarms correctly dismissed
- Claims backed by retrieved evidence
- Same verdict across five repeat runs
- Median time and tokens per incident

The plain LLM has no Alibi levels, so ask it for high, medium or low confidence and document how we map them. Report the results even where Alibi loses. Before any paid run, estimate the token use and ask me.

## 7. Engineering standard

This should read like the work of a strong senior engineer, and a student team must be able to explain every line of it to judges.

- Python 3.11 or newer, typed, with small modules and few dependencies. Suggested: Pydantic, DuckDB, Typer, Jinja2, pytest, ruff. Don't add an agent framework unless you can justify it.
- Suggested layout: `alibi/` (`gateway`, `detect`, `investigate`, `replay`, `diagnose`, `llm`, `report`), `playbooks/`, `prompts/`, `simulator/`, `evaluation/`, `tests/`, `examples/`, `docs/`.
- Commands: `alibi investigate <bundle> --out <dir>`, `alibi generate`, `alibi evaluate`, `alibi demo`.
- One-command setup using Docker, plus a script for machines without it.
- No dead code, no placeholder functions presented as working, no swallowed exceptions, and no comments that only repeat the code.
- Make a git commit after each working step. Never commit secrets.
- Check that dependency licences are compatible, and attribute them.

## 8. Documents

- `README.md`: what it does, one-command setup, how to run on any bundle, sample output, and limits
- `docs/DESIGN.md`: at most 4 printed pages, covering architecture, the framework, adding a class, guardrails and known limits
- `docs/USAGE_DECLARATION.md`: models, versions, tokens, tool calls, external services and AI coding tools used, stated honestly
- `docs/EXPLAINED.md`: a plain walkthrough of the code for our team, with 15 likely judge questions and answers
- `docs/DECK_CHECK.md`: at the end, list which of these claims from our presentation are true in the code and which are not:
  - Replay runs only in a local copy, built from a read-only snapshot
  - The LLM never sets confidence
  - Claims without matching evidence are removed
  - Secrets are masked before the LLM sees them
  - A new failure class needs only a new playbook file
  - The report is generated from the JSON
  - These classes can usually be replayed: pipeline, schema, SQL, data quality and app code
  - Every incident stays within the 15-minute budget

## 9. Milestones

Work in this order. At the end of each milestone, run the tests, show the real output, say what doesn't work yet, and commit.

- **M0, plan (write to docs/PLAN.md, then continue):** summarise the project in your own words. Give the architecture, the bundle schema, the biggest risks, anything in this brief you disagree with, and questions that truly block you. No code yet.
- **M1, thin slice:** bundle loader, gateway, masking, evidence store, and one simulated incident that goes from signal to all three outputs without replay.
- **M2, investigation:** detection, lineage, timeline, hypotheses, playbooks, citation checker, budgets and the false alarm path.
- **M3, replay:** sandbox, undo, inject, contribution shares and confidence levels.
- **M4, evaluation:** full simulator, frozen held-out set, baseline and measured results.
- **M5, attack it:** act as a hostile judge. Try malformed bundles, missing files, prompt injection, path traversal, HTML injection in logs, misleading loud errors and an unseen failure class. Fix what breaks and add a test for each.
- **M6, submission:** documents, clean-machine setup test, sample outputs and a 2-minute demo script.

Target: M1 and M2 by the end of 22 December, M3 and M4 by the end of 23 December, M5 and M6 by the afternoon of 24 December.

**If time runs short, cut in this order:** pair testing, the HTTP adapter, report polish, comparison versions. **Never cut:** read-only enforcement, masking, the citation checker, false alarm detection, honest UNKNOWN results, or the path without replay.

## 10. Definition of done

- [ ] A fresh clone runs with one command on a machine that has never seen the project
- [ ] `alibi investigate` handles any bundle, including one that holds only a signal, without crashing
- [ ] All tests pass without network or API key
- [ ] Every rule in section 3 has a test that would fail if the rule were broken
- [ ] The running example returns the parser commit as PROVEN and the API errors as a minor contributor, with none of its names or strings in the agent code
- [ ] The incident with missing evidence returns UNKNOWN and says what is missing
- [ ] The malicious log line is flagged and changes nothing
- [ ] Results come from the evaluation script, and every number can be regenerated
- [ ] A teammate can explain the design after reading `EXPLAINED.md`

## 11. How to work

- Make sensible decisions on small things and record what you chose. Ask only when a wrong guess would be costly.
- Push back when something here is a bad idea.
- Run code before you say it works, and show the output.
- If a test fails, fix the cause. Never weaken a test or special-case an incident to make it pass.
- Keep updates short: what works, what doesn't, what is next.
- Create a `CLAUDE.md` in M1 with the rules from section 3, the commands and the layout, so that later sessions keep to them.

Start with Milestone 0 now.

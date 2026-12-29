# Usage declaration

This states what Alibi used and what was used to build it. Where something is not known, it says so.

## Inside Alibi (when it runs)

### Reported results: reduced mode, no model

| item | value |
|---|---|
| Language models | **None** for the scores on the 105 simulated incidents and every output in `outputs/` (`--no-llm`). The model runs are listed separately below. |
| Tokens and model calls | 0 in every reported run (`usage.tokens_in`, `usage.tokens_out`, `usage.llm_calls` in each `package.json`). |
| Tool calls (Level 2 runs, 2026-12-29) | 408 in 105 runs: dev 74 in 19, held-out set 1 57 in 15, set 2 57 in 15, set 3 56 in 15, set 4 61 in 15, set 5 103 in 26 (`usage.tool_calls`). |
| Sandbox runs, replay and fix rehearsal | 553 in 105 runs: dev 94, held-out sets 70, 70, 105, 99 and 115 (`usage.sandbox_runs`). |
| Wall time and compute | at most 4.7 s per run on a 4-core Linux container that was busy with two other sets and a video export (the more tolerant reading costs about 1.5 s more than on 25 December); at most 2.7 s on 2026-12-25 with three other runs going; no GPU. A Level 1 run took at most 1.26 s on a MacBook. Each package now also records `usage.cpu_seconds` and `usage.peak_memory_mb` (at most 4.6 s CPU and 103 MB in these runs). |
| External services | None. Reduced mode makes no network access. |

### Model runs for Level 2: Qwen3 8B on a team member's laptop

| item | value |
|---|---|
| Model | Qwen3 8B (Alibaba, Apache 2.0 licence), run by Ollama on a MacBook. Config: `config/local.yaml` and `config/local.Modelfile`, temperature 0, thinking off. |
| Where it is used | One step: when the checks name no cause, it picks one of the numbered evidence lines. Code checks the pick, and the level stays at SUSPECTED or below. The recommendation never uses a model. |
| Final run (2026-12-26, prompt `leads.v3`, commit 43e0f4a) | 48 hand-written incidents: 21 model calls, all valid, 11,792 input and 2,236 output tokens, 4 to 10 s each, $0. Results are in `docs/RESULTS.md`. |
| Earlier runs the same day | The same sets with the earlier prompts `leads.v1` (tools 3) and `leads.v2` (tools 1 to 3), about 600 to 700 tokens per question. |
| Data sent out | None. The model runs on the laptop. |

### Model runs for Level 1: Google Gemini, free tier

All of these were made for Level 1. The recommendation stage never uses a model, by design.

| item | value |
|---|---|
| Model | `gemini-3.6-flash` (Google), through Google's OpenAI-compatible endpoint, `reasoning_effort: low`. Config: `config/gemini.yaml`. |
| Why this model (FAQ Q31) | It has a free tier (FAQ Q14), answered a test request in about 4 s, and in the runs below 22 of 23 replies that arrived were valid JSON for the schema (the other was retried). Its free tier is slow and sometimes overloaded: see the held-out sample. `gemini-3.8-flash` was overloaded (503s and timeouts on 5 tries) and `gemini-3.7-flash` timed out on 2026-12-23, so we did not use them. Alibi does not depend on one model: the provider is a config setting. |
| Running example, full Alibi | 4 model calls, 0 fallbacks, 8,179 input and 2,608 output tokens (737 of them thinking), 101 s. Result: f240528, PROVEN, same as reduced mode. |
| Dev incident `dev_api_major` | Full Alibi: 5 calls, 8,861 in / 1,961 out, 5 tool calls, 78 s, correct. Plain-LLM baseline: 5 calls, 3,820 in / 3,362 out, 15 tool calls, 178 s; named the right event but cited no evidence that resolved. Not a score: one practice incident. |
| Connectivity checks | A few one-line requests to the models above to see which one answered. |
| Free-tier limit | 20 requests per day per model. The dev run stopped there on 2026-12-22 (Pacific date); the held-out run stopped itself at 17 on 2026-12-23. No limit was worked around: one key, one project, one model. |
| Held-out set 2, free-tier sample (2026-12-23) | Full Alibi from frozen commit 2a0afc2, 4 of 15 incidents in the frozen order: 17 requests (retries included), 9 model calls, 26,934 input and 3,927 output tokens (865 thinking), 8 tool calls, 49–180 s per incident, $0 (about $0.035 at list price). 2 model steps timed out and 1 got HTTP 503; 2 incidents fell back to code-only output for at least one step. Results per incident are in `docs/RESULTS.md`. |
| Held-out set 2, free-tier sample (2026-12-24) | Same frozen plan and commit 2a0afc2, next 4 incidents: 16 requests, 15 model calls (all valid), 27,106 input and 12,774 output tokens (6,164 thinking), 2 tool calls, 71–132 s per incident, no fallbacks, $0 (about $0.07 at list price). Both days: 33 requests, 8 of 15 incidents. |
| Plain-LLM baseline on a held-out set | Not run. |
| Data sent to Google | Only masked, simulated bundle text (no real data exists in this project). On the free tier Google may use what is sent to improve its products, so real incident data should be sent only on a paid tier or a provider with a no-training agreement. |
| Accidental request | While setting up, one request went to api.openai.com with a malformed key and was refused (401). Nothing else was sent there. |

When a model is used, each `package.json` records the provider, model, tokens (thinking included), model calls,
failed or truncated replies, tool calls, CPU time and wall time under `usage`.

## Building Alibi

| item | value |
|---|---|
| AI coding tool | **Claude Code** (Anthropic's coding agent), run by the team on a team member's computer and in Anthropic's cloud. It wrote the code, tests, simulator and documents, working from the team's brief (`ALIBI_CLAUDE_CODE_PROMPT.md`). The team directed the work and is responsible for reviewing it. |
| Model behind the coding tool | Claude Opus 5.5 and Claude Opus 5.6, as recorded in the `Co-Authored-By` line of the commits. |
| Tokens used by the coding tool | Not measured by us. The Claude account's usage page has the figure. |
| Organisers' policy on AI coding tools | The organisers' FAQ (v1.0) does not mention AI coding tools. It does say the solution must represent the team's own work (Q73). No answer from the organisers is recorded yet. |
| Plugins of the coding tool | On 2026-12-28 the open-source ECC plugin for Claude Code (review agents and checklists for security, Python, silent failures, tests and accessibility) reviewed the project, and its findings were fixed. The blind test sets v5 to v7 were written by separate Claude sessions. |
| Helpers led by Claude, 2026-12-29 | Claude gave three jobs to **ChatGPT** (Codex, `gpt-6.1-terra`): two on reading evidence in new layouts (about 340 lines of code and tests) and one search for bugs, whose 7 findings Claude confirmed and fixed. **Antigravity** (Gemini Helium High) wrote the blind test sets v8 and v9. Claude wrote the briefs (`docs/helpers/`), read and tested everything that came back, and corrected parts of it. Both ran on plans the team already had, on separate copies without access to GitHub. |
| Other AI tools | Claude also made the presentation and the narrated demo videos, directed by the team. The videos (`docs/demo/`) are real screen recordings of the terminal, the dashboard and the live platform. No model runs in them, except in the scene of the Level 2 video that shows Qwen3 8B on the laptop; the voice is synthetic (macOS text-to-speech). No others are recorded; team members should add any they used. |
| Third-party code | No code copied; two open-licensed fonts are included for the dashboard (`THIRD_PARTY.md`). Our own work is everything under `alibi/`, `simulator/`, `evaluation/`, `playbooks/`, `prompts/`, `config/`, `tests/`, `scripts/` and `docs/`. Third-party components are only the pinned Python dependencies (DuckDB, Pydantic, Typer, Jinja2, PyYAML and their own dependencies), listed with licences in `THIRD_PARTY.md`, and the external model API when one is turned on. |

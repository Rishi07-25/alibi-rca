# Usage declaration

This states what Alibi used and what was used to build it. Where something is not known, it says so.

## Inside Alibi (when it runs)

| item | value |
|---|---|
| Language models used for the reported results | **None.** Every result in `docs/RESULTS.md` and every sample output is from reduced mode (`--no-llm`). |
| Tokens | 0 in every reported run. `usage.tokens_in` and `usage.tokens_out` are 0 in each `package.json`. |
| Tool calls per run (held-out set, reduced mode) | 0–5, median 4 (`usage.tool_calls`). |
| Sandbox replay runs per run (held-out set) | 0–8 (`usage.sandbox_runs`). |
| Wall time per run (held-out set) | at most 1.3 s on a MacBook. |
| External services | None. No network access is needed or made in reduced mode. |
| Model support in the code | `alibi/llm/http_providers.py` can call the Anthropic Messages API or an OpenAI-compatible chat API. The key is read from `.env`. **Neither has been run with a real key.** Model and provider are set in `config/alibi.yaml` (`llm.provider`, `llm.model`); currently `provider: none`. |

When a model is used, each `package.json` records the provider, model, token counts, LLM call count, tool calls and
time under `usage`.

## Building Alibi

| item | value |
|---|---|
| AI coding tool | **Claude Code** (Anthropic's coding agent), run by the team on a team member's computer. It wrote the code, tests, simulator and documents, working from the team's brief (`ALIBI_CLAUDE_CODE_PROMPT.md`). The team directed the work and is responsible for reviewing it. |
| Model behind the coding tool | Shown in the team member's Claude account and session; record the exact model name here before submitting if the organisers ask for it. |
| Tokens used by the coding tool | Not measured by us. The Claude account's usage page has the figure. |
| Organisers' policy on AI coding tools | Asked; no answer recorded yet. |
| Other AI tools | None known to me. Team members should add any they used, for example for the presentation. |
| Third-party code | None copied. Dependencies are listed in `THIRD_PARTY.md`. |

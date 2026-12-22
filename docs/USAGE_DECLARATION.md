# Usage declaration

This states what Alibi used and what was used to build it. Where something is not known, it says so.

## Inside Alibi (when it runs)

| item | value |
|---|---|
| Language models used for the reported results | **None.** Every result in `docs/RESULTS.md` and every sample output is from reduced mode (`--no-llm`). |
| Tokens | 0 in every reported run. `usage.tokens_in` and `usage.tokens_out` are 0 in each `package.json`. |
| Tool calls (reduced mode, 2026-12-22 runs) | dev 75 in 19 runs, held-out set 1 58 in 15 runs, held-out set 2 58 in 15 runs; median 4 per run (`usage.tool_calls`). |
| Sandbox replay runs | dev 62, held-out set 1 46, held-out set 2 48 (`usage.sandbox_runs`). |
| Wall time per run | at most 1.26 s on a MacBook (reduced mode, simulated bundles). |
| Language-model calls | 0 in every reported run. |
| External services | None. No network access is needed or made in reduced mode. |
| Model support in the code | `alibi/llm/http_providers.py` can call the Anthropic Messages API or an OpenAI-compatible chat API. The key is read from `.env`. **Neither has been run with a real key.** Model and provider are set in `config/alibi.yaml` (`llm.provider`, `llm.model`); currently `provider: none`. |

## Estimate for a run with a model (not run; needs the team's yes and a key in `.env`)

How the figure was made: I measured prompt sizes with the built-in fake provider (no network) on held-out set 1. Tokens
are approximated as characters ÷ 4.

- **Prompt size:** 1–2 model calls per incident. Input is a median of 2,749 tokens per incident (maximum 3,836), and
  39,623 tokens for all 15 incidents.
- **Output:** capped by config at 2,000 tokens per call, so at most 4,000 per incident.

Prices are Anthropic list prices per million tokens (input / output): Claude Opus 5.5 $4 / $20, Claude Sonnet 5.5
$2 / $10.

| run | input tokens | output tokens (cap) | Opus 5.5 | Sonnet 5.5 |
|---|---|---|---|---|
| Alibi with a model, one held-out set, once (15 incidents) | ≈ 40 k | ≤ 60 k | ≤ $1.40 | ≤ $0.70 |
| Alibi with a model, all three sets × 5 repeats (245 runs) | ≈ 650 k | ≤ 980 k | ≤ $22 | ≤ $11 |
| Plain-LLM baseline, all three sets once (49 incidents, up to 6 turns each) | not measured; rough bound 5 M | small | ≤ ~$25 | ≤ ~$13 |

- **Retries.** A rejected reply is retried at most twice, so the worst case is three times the Alibi rows.
- **Actual spend is likely lower.** Real replies are usually far below the 2,000-token output cap.
- **Code change.** The Anthropic provider no longer sends `temperature`, because current models reject sampling
  parameters.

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

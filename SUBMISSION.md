# Submission contents (Level 2: complete solution, covering both levels)

Where each required item is in this repository. Everything is simulated or hand-written test data; none of it is real.

| item | where |
|---|---|
| Code | `alibi/` (the agent), `playbooks/`, `prompts/`, `config/`, `simulator/` (incident generator, never imported by the agent), `evaluation/` (scoring), `alibi/ui/` (local dashboard), `live/` (the platform that a person can break), `tests/` (686 tests), `scripts/setup.sh`, `Dockerfile` |
| README | [README.md](README.md): system requirements, setup, model configuration, input and output format, sample run, limits |
| Design document | [docs/DESIGN.pdf](docs/DESIGN.pdf) (3 A4 pages, limit 4); the same text as [docs/DESIGN.md](docs/DESIGN.md) |
| Approval packages | `package.json` per incident, validated against [schemas/package.schema.json](schemas/package.schema.json), with `report.html` beside it as the readable version. Each holds the diagnosis and the recommendation: action, justification with evidence, rehearsal, alternatives, risks, impact, validation and rollback. `proposed_fix.patch` and `rollback.patch` are included when a file would change. Every package ends at the human gate (`awaiting_review`, `changes_applied: false`). |
| Human approval | `alibi/review.py`, used by `alibi review` and the dashboard: approve, reject or send back. An example of a case that was sent back and investigated again is in `examples/outputs/running_example/` (`review.json` and `revision-2/`). |
| Reasoning traces | `trace.jsonl` beside each package: one line per step, with tool calls, checks, hypotheses opened and rejected, replay runs, loop-backs, model calls (prompt hash, tokens) and the decision with its rule. Gemini does not return its hidden thinking, so traces hold the model's replies and token counts, not its chain of thought. |
| Usage declaration | [docs/USAGE_DECLARATION.md](docs/USAGE_DECLARATION.md): models, versions, tools, external services, tokens, model calls, tool calls, time and compute |
| Sample incident inputs | `examples/bundles/` (6 bundles), ground truth apart in `examples/truth/` |
| Generated outputs | `examples/outputs/` (samples); `outputs/` (all 105 dev and held-out incidents, reduced mode, index in [outputs/INDEX.md](outputs/INDEX.md)); `outputs/llm/heldout_v2_free_tier_2026-12-23/` and `outputs/llm/heldout_v2_free_tier_2026-12-24/` (Gemini sample from Level 1, 8 of 15 held-out incidents, with every attempt, in the Level 1 package format) |
| Results | [docs/RESULTS.md](docs/RESULTS.md) |
| Live demo | [docs/DEMO.md](docs/DEMO.md): a five-minute script, with what each step shows, and a three-minute one where a judge breaks the live platform |
| Demo video | [docs/demo/alibi_level2_demo.mp4](docs/demo/alibi_level2_demo.mp4): both levels, the live platform and the local model, 3:30. Narration and sources in [docs/demo/NARRATION.md](docs/demo/NARRATION.md). The two Level 1 videos are beside it. |
| Presentation | Submitted as a separate link; made with Claude (see the usage declaration). Claims checked in [docs/DECK_CHECK.md](docs/DECK_CHECK.md), live demo script above |

120 packages in the repository, each with its trace and report (checked 2026-12-25).

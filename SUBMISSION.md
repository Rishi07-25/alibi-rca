# Submission contents (Level 1)

Where each required item is in this repository. Everything is simulated data from our own generator.

| item | where |
|---|---|
| Code | `alibi/` (the agent), `playbooks/`, `prompts/`, `config/`, `simulator/` (incident generator, never imported by the agent), `evaluation/` (scoring), `alibi/ui/` (local dashboard), `tests/` (164 tests), `scripts/setup.sh`, `Dockerfile` |
| README | [README.md](README.md): system requirements, setup, model configuration, input and output format, sample run, limits |
| Design document | [docs/DESIGN.pdf](docs/DESIGN.pdf) (4 A4 pages); the same text as [docs/DESIGN.md](docs/DESIGN.md) |
| Approval packages | `package.json` per incident, validated against [schemas/package.schema.json](schemas/package.schema.json). Every one ends at the human review gate (`human_gate.state: awaiting_review`; approve, reject or request more investigation; nothing applied). Readable version: `report.html` beside it. These are Level 1 diagnosis packages; proposed fixes, validation and rollback are Level 2 and are marked as not produced. |
| Reasoning traces | `trace.jsonl` beside each package: one line per step, with tool calls, checks, hypotheses opened and rejected, replay runs, loop-backs, model calls (prompt hash, tokens) and the decision with its rule. Gemini does not return its hidden thinking, so traces hold the model's replies and token counts, not its chain of thought. |
| Usage declaration | [docs/USAGE_DECLARATION.md](docs/USAGE_DECLARATION.md): models, versions, tools, external services, tokens, model calls, tool calls, time and compute |
| Sample incident inputs | `examples/bundles/` (6 bundles), ground truth apart in `examples/truth/` |
| Generated outputs | `examples/outputs/` (samples); `outputs/` (all 49 dev and held-out incidents, reduced mode, index in [outputs/INDEX.md](outputs/INDEX.md)); `outputs/llm/heldout_v2_free_tier_2026-12-23/` and `outputs/llm/heldout_v2_free_tier_2026-12-24/` (Gemini sample, 8 of 15 held-out incidents, with every attempt) |
| Results | [docs/RESULTS.md](docs/RESULTS.md) |
| Demo video | [docs/demo/alibi_console_demo.mp4](docs/demo/alibi_console_demo.mp4): Alibi running live in the terminal, 2:17. A second video shows the optional dashboard: [docs/demo/alibi_demo.mp4](docs/demo/alibi_demo.mp4), 2:13. Narration and sources in [docs/demo/NARRATION.md](docs/demo/NARRATION.md) |
| Presentation | Submitted as a separate link; made with Claude (see the usage declaration). Claims checked in [docs/DECK_CHECK.md](docs/DECK_CHECK.md), live demo script in [docs/DEMO.md](docs/DEMO.md) |

63 packages in the repository, each with its trace and report (checked 2026-12-24).

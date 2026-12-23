# Two-minute demo script

This is the script for a live demo. The recorded video has its own narration script, submitted next to it.

Setup beforehand: run `./scripts/setup.sh` once. Open a terminal in the repo with a large font. Have
`out/demo/report.html` ready to open in a browser.

| time | do | say |
|---|---|---|
| 0:00 | Show the alert: `cat examples/bundles/running_example/signal.json` | "On-time delivery for Chennai fell from 97% to 24%. The on-call engineer's first look shows hundreds of HTTP 429 errors from a partner API. That's the obvious suspect." |
| 0:15 | `grep -c 429 examples/bundles/running_example/logs/api_client.log` | "141 error lines. Most tools, and most people, would blame this." |
| 0:25 | `.venv/bin/alibi demo` | "Alibi reads the bundle read-only and masks secrets. It checks the baseline, builds lineage and a timeline, and lists every suspect." |
| 0:35 | Point at the output lines | "Root cause: a parser commit that silently stopped converting local time to UTC. **PROVEN**. Reverting it in a sandbox recovers 94% of the drop, and injecting it alone recreates 99%. The API errors are real but explain 1–6%. A minor contributor. The config change has an alibi. The deploy isn't upstream." |
| 0:55 | Open `out/demo/report.html`; scroll to the replay chart | "Each bar is a replay in an offline DuckDB sandbox. External access is off, only SQL runs, and there are time and memory limits. The confidence level is set by code from these numbers. The language model can't set it." |
| 1:15 | Scroll to evidence; click one evidence ID | "Every claim cites a line we actually read. Claims that fail the check are removed, and if the root-cause claim fails, the answer becomes UNKNOWN." |
| 1:30 | Show `docs/RESULTS.md` table | "On 15 held-out simulated incidents, frozen before the first run: 12 correct and 2 wrong at high confidence. Blaming the loudest error: 8 correct and 6 wrong at high confidence. These are simulated incidents, and our misses are documented." |
| 1:50 | Close | "When there's no replay material, Alibi still answers, and says exactly what it couldn't prove." |

If something fails live, fall back to the committed outputs in `examples/outputs/running_example/`.

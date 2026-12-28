# Live demo script (Levels 1 and 2)

About five minutes in the terminal, with no network. The dashboard is the backup: the same agent, the same answers.

**Want the strongest start?** Begin with [the live platform](#let-a-judge-break-it-three-minutes), then show the package.

**Before you start:** run `./scripts/setup.sh` once. Open a terminal in the project folder, make the font large, make the
window at least 100 characters wide, and clear old runs with `rm -rf out/live`. Open `out/live/report.html` in a
browser tab only after step 2 has made it.

The organisers want to see: the signal, the start of the investigation, the tools, other hypotheses, the cause, the
evidence, the uncertainty, the recommendation and the approval package. The last column says where each one is.

| time | do | say | shows |
|---|---|---|---|
| 0:00 | `cat examples/bundles/running_example/signal.json` | "On-time delivery in Chennai fell from 97% to 24%. One log is full of errors from a partner API. Most people would blame that." | signal |
| 0:25 | `.venv/bin/alibi investigate examples/bundles/running_example --out out/live --no-llm` | "Alibi reads the evidence read-only, opens every change before the drop as a suspect, and tests each one in an offline sandbox. No language model is running." | start |
| 0:50 | Point at **What broke** and **Confidence** | "A quiet code change dropped a time zone conversion. Undo it, and 94% of the damage goes away. Put it alone into a healthy pipeline, and 99% comes back. That is what we call proven." | cause |
| 1:15 | Point at **Not the cause** | "The loud errors are real, but undoing them repairs 1%." | other hypotheses |
| 1:30 | Point at **Recommended** | "Now Level 2. It proposes putting three lines back. Before showing us that, it rehearsed the fix: on-time delivery goes from 24% to 93%, and not one correct row became wrong." | recommendation |
| 2:00 | Open `out/live/report.html`, scroll through Recommendation | "Risks, who is affected, in which order to recalculate, how to check it, how to undo it. Every claim links to the lines it came from." | evidence, package |
| 2:35 | `grep -E '"(tool_call\|option_rehearsed\|human_gate)"' out/live/trace.jsonl` | "Every tool call and decision is on record. The last step is the human gate. The agent stops there, because it has no way to go on." | tools, trace |
| 2:55 | `.venv/bin/alibi review out/live --by "Rishi" --ask "Why not EVT-782? It has the most errors."` | "As the reviewer I'm not convinced, so I send it back. It investigates again, looks twice as far back, and answers with a measurement." | gate |
| 3:25 | `.venv/bin/alibi review out/live/revision-2 --by "Rishi" --approve` | "Now I approve. Look at the last line: Alibi applied nothing. I get the patch and the steps, and the change goes through our normal release." | gate |
| 3:50 | `.venv/bin/alibi investigate examples/bundles/sample_missing_evidence --out out/live2 --no-llm` | "Here the change history is missing. It says Unknown, proposes no change, and lists what to collect." | uncertainty |
| 4:20 | Show the first table in `docs/RESULTS.md` | "On 56 new simulated incidents, the first run named 43 of the 49 real causes and blamed nothing in the other 7. Blaming the loudest error finds 28 of 49. On folders from tools it had never seen, it names only 1 or 2 in 12, and says so. It was never confidently wrong there." | results |

## Let a judge break it (three minutes)

Set up before you go on: two terminals side by side, the platform page on the screen that the judges see.

```
.venv/bin/alibi watch --source http://127.0.0.1:8800/evidence --no-browser
.venv/bin/python -m live
```

| time | do | say | shows |
|---|---|---|---|
| 0:00 | Show the platform page | "This is a running pipeline. One hour of parcels passes every four seconds. The errors at the bottom are real, and harmless." | signal |
| 0:20 | "Please break it. Press any button, or change any line of the SQL. Don't tell us which." | "Alibi isn't told either. It only gets the alert." | start |
| 0:45 | Turn to Alibi's terminal | "The alert started it. It has read the commits, logs, metrics and runs over a read-only address. This is what was broken, and this is the proof." | cause, evidence |
| 1:20 | Point at **Recommended** | "It ran the pipeline again without that change, and with only that change. Then it rehearsed the fix. It has not touched the platform: write attempts, zero." | recommendation, gate |
| 1:50 | `.venv/bin/alibi review out/watch/run-1 --by "Rishi" --approve` | "I approve. That records my decision. It still changes nothing." | gate |
| 2:10 | `git -C out/live/repo apply ../../watch/run-1/proposed_fix.patch` | "Now I apply the patch, as a person." | |
| 2:20 | Wait for the next hour on the page | "And the pipeline is healthy again." | proof |

- For a partner change or a lost permission there is no patch, because the fix is not in our code. Alibi says who has to do
  what. Press **Put everything back** to play that person.
- If an edit changes no number and stops no job, no alert fires. Say so: "that edit was harmless."
- `run-1` counts up with each alert. The terminal prints the exact folder.

**If they bring their own incident:** `.venv/bin/alibi investigate path/to/folder --out out/theirs --no-llm`. Any folder with
a signal works. If it says UNKNOWN, read out what is missing. That is the right answer, not a failure.

**If they ask for a change to an incident:** edit a copy of a bundle, for example delete `changes.json`, and run it again.

**Backup:** `.venv/bin/alibi ui`, pick the running example, press **Investigate**, scroll to the proposed fix, type a name and
a question at the bottom, and press **Send back with a question**.

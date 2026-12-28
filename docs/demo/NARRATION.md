# Demo videos: narration

## Level 2 terminal demo (the main video)

[alibi_level2_demo.mp4](alibi_level2_demo.mp4), 3:30, with captions in the picture and as
[alibi_level2_demo.srt](alibi_level2_demo.srt).

It is a real recording on the team's laptop on 26 and 27 December 2026, on test data that we made. Only the scene marked
"local model" uses a language model.
A script typed the commands so the screen matches the words; every command really ran, and no output was edited. Long
outputs are shown in two steps, so that each part is on screen while it is explained. In the approval step, the typing is
played at double speed. The report shown for about eight seconds at 1:08 is the one that run wrote; it was filmed
separately in a browser. The voice, captions and label were added afterwards; the voice is synthetic (macOS
text-to-speech).

At 3:09 the voice and the table count 7 incidents that had no cause to find as "right cause". A box added on 28 December
shows the fair count: 43 of 49 causes named, and 7 of 7 rightly blamed on nothing. The table in the README has been corrected too.

The live platform was filmed in a browser in one take. A script pressed the button with real mouse events and applied the
patch with `git apply`. Waiting times longer than 3 seconds would be played faster and marked so; none was needed.

| time | on screen | said |
|---|---|---|
| 0:00 | The alert file, then the end of the API log | In Chennai, on-time deliveries just fell from ninety-seven percent to twenty-four. The logs are full of errors from a partner company. It looks obvious who did it. But is it true? |
| 0:12 | `alibi investigate` runs live | This is Alibi, running live on our laptop, on simulated data, with no language model. Every recent change is a suspect. In a safe, offline copy, Alibi undoes each one, and asks: does the problem go away? |
| 0:27 | Its answer: cause, confidence, and what is not the cause | A small code change is the cause. Undo it, and ninety-four percent of the drop disappears. Add it alone to a healthy pipeline, and ninety-nine percent comes back. The partner errors are real, but undoing them repairs only one percent. |
| 0:43 | The same output, continued: the recommended fix, risk, impact, checks and rollback | Level Two starts here. What should we do about it? Alibi builds a fix from the evidence, and rehearses it before anyone sees it. On-time delivery goes from twenty-four percent to ninety-three, and no correct row becomes wrong. |
| 0:57 | `proposed_fix.patch` | This is the whole fix. Three lines go back in. They come from the recorded change itself. No language model can write or edit a fix. |
| 1:07 | The files of the package, then the report in a browser | The approval package also covers the risks, who is affected, how to check the fix, and how to undo it. The claims link to their evidence. |
| 1:16 | `trace.jsonl`, one line per step | Every tool call and decision is on record. And the last decision is always the same. The agent stops, and waits for a person. |
| 1:25 | `alibi review --ask`, run live | I'm the reviewer, and I'm not convinced. The partner has the most errors, so I send it back with a question. Alibi investigates again, looks twice as far back, and answers with a measurement. The partner explains six percent of the damage at most. |
| 1:41 | `alibi review --approve`, run live | Now I approve. Read the first line. Alibi applied nothing. The team gets the patch and the steps, and releases it the normal way. |
| 1:50 | The live platform, healthy | You can also break it yourself. This is a small parcel platform on the same laptop. The code repository and the SQL jobs are real, and the parcels are simulated. One hour passes every four seconds. |
| 2:04 | One button pressed, then the alert | I press one button, and a commit flips one sign in the on-time rule. Nobody tells Alibi. The numbers fall, the alert fires, and Alibi starts by itself. |
| 2:19 | Alibi's own page: root cause, proven | It reads the evidence, tests the changes, and names the commit. Undo it, and the whole drop goes away. The noisy partner errors didn't fool it. The cause is proven. |
| 2:31 | The platform again: back to normal | A person applies the patch. And the next hour is healthy again. |
| 2:36 | One hand-written incident, run live with Qwen3 8B on the laptop | Sometimes no number points to the cause. This job can't find its file, and rules alone say unknown. So a small language model on this laptop reads the team chat. It points to the moved spreadsheets. That is a lead and not proof, so it stays at suspected. On our twelve hardest cases, the model took Alibi from three right to eleven. |
| 2:58 | Missing evidence, run live: UNKNOWN | When the evidence is missing, Alibi says so. Here there is no change history, so the answer is unknown. It proposes no change, and lists what to collect. |
| 3:09 | The results table from the README | On fifty-six new simulated incidents, the first run found the right cause in fifty, and made a fully right recommendation in fifty. Blaming the loudest error finds twenty-eight. Four times, Alibi was wrong and confident, and our results show each one. Don't guess who did it. Check the alibis. |

| said | source |
|---|---|
| 97% to 24%; 24% to 93% | baseline median 0.9665, signal value 0.2431 and rehearsal result 0.9266, `examples/outputs/running_example/package.json` |
| 94% and 99%; 1% and at most 6% | replay results in the same package |
| twice as far back | the first run looks back 72 hours, a case that is sent back 144 hours |
| three right to eleven | tool set 4 without a model on the current code, and with the local model, [RESULTS.md](../RESULTS.md). We wrote the incidents and the prompt. |
| 50, 50, 28 and 4 of 56 | first runs on held-out sets 3 to 5, [RESULTS.md](../RESULTS.md), no-LLM mode |

## Level 1 terminal demo

[alibi_console_demo.mp4](alibi_console_demo.mp4), 2:17, with captions in the picture and as
[alibi_console_demo.srt](alibi_console_demo.srt).

It is a real recording of the Terminal on the team's laptop, on simulated data and in no-LLM mode. A script typed the
commands at human speed so the screen matches the words; every command really ran, and no output was edited. The
report shown for about four seconds at 1:20 is the one that run wrote; it was filmed separately in a browser. The voice,
captions and the "simulated data" label were added afterwards; the voice is synthetic (macOS text-to-speech). The
`alibi` commands are those in the README; `cat`, `tail`, `grep` and `jq` only show files.

| time | on screen | said |
|---|---|---|
| 0:01 | The alert file, then the end of the API log | In Chennai, on-time deliveries just fell from ninety-seven percent to twenty-four. The logs are full of errors from a partner company. It looks obvious who did it. But is it true? |
| 0:13 | What is in the evidence folder; 141 error lines counted | This is Alibi. It treats an incident like a detective case. Every recent change is a suspect, and every suspect gets tested before anyone is blamed. This is simulated data, and no language model is running. |
| 0:27 | `alibi demo` runs live | Here it is, running live on our laptop. It checks that the alarm is real, finds five suspects, and tests them. It can only read the evidence. It can't change it. |
| 0:39 | The result: root cause, confidence, contributor, rejected suspects | Now the test. In a safe, offline copy, Alibi undoes one suspect, and asks: does the problem go away? Then it adds that suspect alone, and asks: does the problem come back? |
| 0:52 | The same output: PROVEN, undo 94%, inject 99% | This small code change passes both. Undo it, and ninety-four percent of the drop disappears. Add it alone, and ninety-nine percent comes back. That's a test, not a guess. |
| 1:04 | The same output: the API errors, 1% and 6% | The partner errors were real, all one hundred and forty-one of them. But they explain six percent of the drop at most. They were loud, not guilty. |
| 1:13 | The commit diff | Here's the change itself. Someone removed a time zone correction, and it never logged an error. |
| 1:20 | The report in a browser, then the human review gate in `package.json` | Alibi also writes a full report, with every claim linked to its evidence. Then it stops. A person approves it or rejects it. Nothing is ever changed automatically. |
| 1:31 | A false alarm, run live | It also knows when to blame nobody. This dip is normal for that day of the week, so it's a false alarm. |
| 1:38 | Missing evidence, run live: UNKNOWN and the list of what is missing | And when the evidence is missing, it says so. Here the change history is gone. So the answer is unknown, with a list of what it needs. |
| 1:47 | No replay material, run live: SUPPORTED | There are limits. The replay test needs the pipeline's code and data, and some faults can't be replayed at all. Without a replay, this case stops at Supported, not Proven. |
| 1:58 | The results table from the README | On thirty simulated incidents that we held back for testing, Alibi was right on twenty-seven. Blaming the loudest error was right on fifteen. Testing the fixes comes next, in Level 2. Don't guess who did it. Check the alibis. |

## Level 1 dashboard demo

[alibi_demo.mp4](alibi_demo.mp4), 2:13, with captions in the picture and as [alibi_demo.srt](alibi_demo.srt).

It is a real recording of `alibi ui` in no-LLM mode, on simulated data. Every investigation in it runs live; a script
moves the mouse so the screen matches the words, and no result was edited. The page shows the agent's steps at reading
speed and states the real run time. The voice is synthetic (macOS text-to-speech).
The closing slide is a still picture; it was updated on 24 December to match the presentation.

| time | on screen | said |
|---|---|---|
| 0:00 | The alert and the loudest log | In Chennai, on-time deliveries just fell from ninety-seven percent to twenty-four. The logs are full of errors from a partner company. It looks obvious who did it. But is it true? |
| 0:12 | The same page; labels for simulated data and no-LLM mode | This is Alibi. It treats an incident like a detective case. Every recent change is a suspect, and every suspect gets tested before anyone is blamed. This is simulated data, and no language model is running. |
| 0:26 | Investigate pressed; the agent runs live | First, it checks that the alarm is real. Then it works backwards through the data pipeline, and finds five suspects. It can only read the evidence. It can't change it. |
| 0:38 | Suspects side by side, with undo and inject bars | Now the test. In a safe, offline copy, Alibi undoes one suspect, and asks: does the problem go away? Then it adds that suspect alone, and asks: does the problem come back? |
| 0:51 | The commit that passes both tests | This small code change passes both. Undo it, and ninety-four percent of the drop disappears. Add it alone, and ninety-nine percent comes back. That's a test, not a guess. |
| 1:03 | The partner API: 141 error lines, 1% and 6% | The partner errors were real, all one hundred and forty-one of them. But they explain six percent of the drop at most. They were loud, not guilty. |
| 1:12 | The commit diff, opened from its source link | Click any source, and you see the exact lines. Here's the cause. Someone removed a time zone correction, and it never logged an error. |
| 1:21 | Human review: name and Approve | Then Alibi stops. A person reads the case, and approves it or rejects it. Nothing is ever changed automatically. |
| 1:29 | A false alarm, run live | It also knows when to blame nobody. This dip is normal for that day of the week, so it's a false alarm. |
| 1:36 | Missing evidence, run live: Unknown | And when the evidence is missing, it says so. Here the change history is gone. So the answer is unknown, with a list of what it needs. |
| 1:45 | No replay material, run live: Supported | There are limits. The replay test needs the pipeline's code and data, and some faults can't be replayed at all. Without a replay, this case stops at Supported, not Proven. |
| 1:57 | Slide 14: results | On thirty simulated incidents that we held back for testing, Alibi was right on twenty-seven. Blaming the loudest error was right on fifteen. Testing the fixes comes next, in Level 2. Don't guess who did it. Check the alibis. |

## Where each number comes from (both Level 1 videos)

| said | source |
|---|---|
| 97% to 24% | baseline median 0.9665 and signal value 0.2431, `examples/outputs/running_example/package.json` |
| 94% and 99%; at most 6% | replay results in the same package: undo 94.3%, inject 98.7%; API errors 1.3% and 5.7% |
| 141 errors | `grep -c 429 examples/bundles/running_example/logs/api_client.log` |
| 27 of 30, 15 of 30 | [RESULTS.md](../RESULTS.md), no-LLM mode: Alibi 12/15 and 15/15, loudest error 8/15 and 7/15. Set 2 uses a corrected simulator answer key and new seeds. |

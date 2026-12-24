# Demo video: narration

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

## Where each number comes from

| said | source |
|---|---|
| 97% to 24% | baseline median 0.9665 and signal value 0.2431, `examples/outputs/running_example/package.json` |
| 94% and 99%; at most 6% | replay results in the same package: undo 94.3%, inject 98.7%; API errors 1.3% and 5.7% |
| 141 errors | `grep -c 429 examples/bundles/running_example/logs/api_client.log` |
| 27 of 30, 15 of 30 | [RESULTS.md](../RESULTS.md), no-LLM mode: Alibi 12/15 and 15/15, loudest error 8/15 and 7/15. Set 2 uses a corrected simulator answer key and new seeds. |

# Two-minute live demo script

The recorded videos and their narration are in [demo/](demo/NARRATION.md). This is the script for showing it in person.

Setup beforehand: run `./scripts/setup.sh` once, then `.venv/bin/alibi ui`. It works without a network. Make the
browser window as large as the screen allows.

| time | do | say |
|---|---|---|
| 0:00 | Leave the first incident selected | "On-time delivery in Chennai fell from 97% to 24%. One log has 141 errors from a partner API. Most people would blame that." |
| 0:15 | Press **Investigate** | "Alibi reads the evidence read-only and checks that the alarm is real. Then it opens every change and event before the drop as a suspect." |
| 0:30 | Scroll to the suspects | "Each suspect gets the same two tests in an offline sandbox. Undo it: does the problem go away? Add it alone: does the problem come back?" |
| 0:45 | Point at the first two cards | "This quiet commit passes both, 94% and 99%. The API errors explain 6% at most. The config change has an alibi. The deploy isn't upstream." |
| 1:00 | Click the `.diff` source on the first card | "Every claim links to lines Alibi actually read. The commit dropped a time zone conversion. If the root-cause claim can't be checked, the answer becomes Unknown." |
| 1:15 | Scroll to the review; approve | "Code sets the confidence from fixed rules, never the language model. A person decides, and nothing is applied." |
| 1:25 | Run the missing-evidence incident | "Here the change history is gone, so it says Unknown and lists what it needs." |
| 1:40 | Show the table in `docs/RESULTS.md` | "On 30 held-out simulated incidents without a language model: 27 right, against 15 for blaming the loudest error. Two of our misses were at high confidence, and we document why." |

Judges can also type their own description under **Or describe a problem**, or open their own evidence with
`.venv/bin/alibi ui --bundles path/to/bundle`.

**In the terminal instead:** `.venv/bin/alibi demo` gives the same answer in the terminal, and the committed outputs are in
`examples/outputs/running_example/`.

# Console demo: a real recording of Alibi running in Terminal

Recorded on 2026-12-24 on the team laptop (Apple M1 Pro, macOS), no language model (`--no-llm`), from `main` at
15942bf. `driver.py` types each command with human-like timing and really runs it; every line of output on screen
is the real, unedited output. Nothing printed is made up.

- `console_take.mp4`: one continuous take of the Terminal window, 1984x1028, H.264, no audio.
- `report_take.mp4`: the real `out/demo/report.html` produced by that take's `alibi demo`, in Chrome with a
  throwaway profile, same screen region, 20.5 s. A separate take because switching apps during the main take moved
  other windows into the recorded region on this Mac. It is the insert for segment c08.
- `log.json`: start of each narration segment in `console_take.mp4` (seconds from the first frame). Each segment
  lasts its audio length + 0.5 s.
- `s01`–`s12`, `c03`, `c07`, `c08` `.wav`: narration in order s01 s02 c03 s04 s05 s06 c07 c08 s09 s10 s11 s12.
  s-files are from `demo_narration/v2`; c-files are new (text in `new_segments.txt`), same voice and settings.
- `record.sh` / `driver.py` / `report_take.sh`: how it was recorded (`./record.sh <repo>`; `./report_take.sh <repo>`).

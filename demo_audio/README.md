# Demo narration audio

Made on 2026-12-23 with macOS `say`, voice **Daniel (Enhanced)** (en_GB), rate 170 words a minute, converted with
`afconvert` to 16-bit mono WAV at 24 kHz. `segments.txt` has the exact text spoken. "SQL", "API" and "JSON" are
respelled there (S Q L, A P I, Jay-son) for speech only; captions should use the normal spelling.

Every figure is from real reduced-mode output: `examples/outputs/running_example/package.json` (baseline 0.9665,
five suspects, undo 94.3% / inject 98.7% for f240528, 1.3% / 5.7% for EVT-782, 0% for CFG-2618, 141 HTTP 429 lines
in `logs/api_client.log`), `examples/outputs/sample_false_alarm/` (weekly dip), `examples/outputs/sample_no_replay/`
(SUPPORTED) and `docs/RESULTS.md` (27/30 and 15/30 on the two held-out sets, reduced mode).

| file | seconds |
|---|---|
| s01.wav | 11.1 |
| s02.wav | 12.1 |
| s03.wav | 8.4 |
| s04.wav | 11.3 |
| s05.wav | 6.8 |
| s06.wav | 12.7 |
| s07.wav | 9.9 |
| s08.wav | 9.1 |
| s09.wav | 12.3 |
| s10.wav | 13.3 |
| s11.wav | 15.7 |
| total | 122.6 |

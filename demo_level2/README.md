# Level 2 console demo

`narration.txt` has the text for each segment (`v01` to `v11`). `record.sh <repo>` records the Terminal while
`driver.py` types and really runs every command. `report_take.sh <repo>` films the report that this run wrote.
Voice: macOS `say`, Daniel (Enhanced), 170 words a minute, 16-bit mono WAV at 24 kHz, the same as the Level 1 video.

Two more takes, added on 26 December:
- `live_take.py <repo>` films the live platform in Chrome: a fault, the alert, Alibi's answer, the patch and the recovery
  (`l1` to `l4`). It presses the buttons with real mouse events and changes nothing on the page. `--shots DIR` rehearses it.
- `record_model.sh <repo>` films one incident with the local model in the Terminal (`m1`).

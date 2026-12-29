# Job 4: times, change lists and row IDs that Alibi reads past

Read `CLAUDE.md` and `docs/helpers/job1_chatgpt_reading.md` first. The same limits apply: which files you may change, what you must never do,
how to check. Add tests to `tests/test_reading_more.py`. Set v8 is now practice too, first run 1 of 12. Its measurements are read in
all 12 incidents, but the alert or the changes have no time in most of them. These are the general reasons, in order of value:

1. **The zone is in the field name.** `created_at_utc`, `synced_at_ist`, `triggered_at_utc`, `merged_at_cet`, `not_after_iso`. A time key
   followed by `_utc`, `_iso`, `_local` or a zone abbreviation that `timeutil.zone_named` knows is that time key. Prefer the
   `_utc` one when there are several. A local one without an offset in its value takes the zone from the name. Do it once, where time
   keys are looked up (`get(rec, *TS_KEYS)` and its relatives for alerts, changes, windows, logs), not per tool.
   The same for windows: start and end with such a suffix, or `window_start_utc`, `planned_start_cet`.
2. **Several changes in one text or patch file.** A header line before each part names an ID and a time, as in
   `--- MR !99 | commit abc1234 | Merged: 03/02/2026 18:10 IST | Author: ...` or `--- CHG-77 (abc1234) | 2026-05-02 10:15 CET`. Each such part
   is one change with its own ID, time, title, author and touched files. A file with several `commit <hash>` / `Date:` blocks is several
   changes as well, even with comment lines above the first. Keep both IDs (number and commit) in the summary.
3. **A column that differs in every row is not a component.** A run ID or a path with a date in it must not split one series into one
   series per row. Use the file or another column as the component.
4. **An alert whose text is in nested fields.** `incident.title`, `details`, `monitor_name`, `alert_type` with `metric`, `observed_value`,
   `expected_range`: take the title, the time and the metric when they are there, one level deeper than today.
5. **An alert that is only a mail or a chat message** should still give a symptom when a figure clearly left its usual range at that
   time. See how `alibi/detect/freetext.py` does it, and extend it only if points 1 to 4 don't solve it.

Work in this order. After each point run sets v1 to v8 (four at a time). None of v1 to v7 may get worse, and nothing may be wrong at high
confidence. For each point, one test with an invented example and one with a harmless look-alike.
Stop after 25 minutes with a working state. End with the scores before and after each point.

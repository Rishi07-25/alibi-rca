# Job 2: write 12 incidents that an investigator must solve

Write a test set for a tool that investigates failures in data systems. You don't know the tool, and you must not look for it: use
only this page and this empty folder. No network, no other folders.

Write 12 incidents, `b8_01` to `b8_12`. Each is a folder `bundles/b8_NN/` with 4 to 8 files, as an engineer would export them during a
real incident, and an answer file `truth/b8_NN.json`.

**Evidence files**
- Use the real export layouts of well-known tools: orchestrators, warehouses, streaming, CI/CD, version control, monitoring, ticketing,
  chat, email, cloud audit logs, schema registries, data-quality tools. Use many different tools and mix CSV, JSON, logs, diffs, text.
- Every company, person, system and number is invented. Use different industries, countries, time zones and date formats.
- Include: how the problem was noticed, a series of measurements with a long healthy time before the failure (at least 30 points in at
  least 8 of the 12), what changed around that time (2 to 6 changes, mostly innocent), and logs or errors.
- Each incident has a tempting wrong answer: a loud but harmless error, or an innocent change near the start.
- Never write the answer out in the evidence. It must follow from timing, dependencies and content. All files of one incident must
  agree with each other: check times, zones, numbers and names.
- Keep each file under 60 KB. Generate long series with a small Python script in `scratch/`, not by hand.

**Mix:** 9 or 10 incidents with one true cause of different kinds (code, SQL, configuration, schema change, permission, expired
credential, late or partial upstream data, capacity, time zone or calendar, dependency upgrade), 1 or 2 false alarms (`false_alarm`:
the numbers are normal or the drop is planned) and 1 where the evidence can't decide (`unknown`).

**Answer file**
```
{"incident": "b8_01", "verdict": "incident", "cause": ["<text that identifies the true change or fault exactly as written in the
evidence, e.g. its commit, ticket or change number>", "<a second such text>"], "class": "<kind>", "explanation": "<why the evidence
shows it>", "tempting_wrong_answer": "<what looks guilty and why it isn't>"}
```
`verdict` is `incident`, `false_alarm` or `unknown`. For the last two, `cause` is `[]`. A cause text must not also match an innocent
change.

**Before you finish**, reread each incident as an outsider, using only the evidence, and confirm that the answer follows. Fix or
replace any that doesn't. **Stop after 25 minutes** with complete incidents only; fewer than 12 is fine. End with a list: number,
tools used, cause, and doubts.
